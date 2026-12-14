// The items Go code defines, as go/ast reads them (tak/testing/target/symbols.py, reader tak_json): every .go file under the
// folder given (test files too; vendor, testdata, folders starting with . or _ and the -skip folders left out), one
// JSON object on stdout:
//
//	{"files": [files read], "items": [{name, kind, parent, file, line, col, end_line, end_col}]}
//
// A file that does not parse is not in "files" (tak reads the profile's regexes for it). Syntax only: no build,
// no type check. Standard library only.
package main

import (
	"encoding/json"
	"flag"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type item struct {
	Name    string `json:"name"`
	Kind    string `json:"kind"`
	Parent  string `json:"parent"`
	File    string `json:"file"`
	Line    int    `json:"line"`
	Col     int    `json:"col"`
	EndLine int    `json:"end_line"`
	EndCol  int    `json:"end_col"`
}

type table struct {
	Files []string `json:"files"`
	Items []item   `json:"items"`
}

// typeName is the name of a receiver's type: T of `*T`, `T[K]`, `pkg.T`.
func typeName(e ast.Expr) string {
	switch t := e.(type) {
	case *ast.StarExpr:
		return typeName(t.X)
	case *ast.ParenExpr:
		return typeName(t.X)
	case *ast.IndexExpr:
		return typeName(t.X)
	case *ast.IndexListExpr:
		return typeName(t.X)
	case *ast.SelectorExpr:
		return t.Sel.Name
	case *ast.Ident:
		return t.Name
	}
	return ""
}

func main() {
	skip := flag.String("skip", "", "folder names to leave out, comma-separated")
	flag.Parse()
	root := "."
	if flag.NArg() > 0 {
		root = flag.Arg(0)
	}
	skipped := map[string]bool{"vendor": true, "testdata": true, "node_modules": true}
	for _, s := range strings.Split(*skip, ",") {
		if s != "" {
			skipped[s] = true
		}
	}
	fset := token.NewFileSet()
	out := table{Files: []string{}, Items: []item{}}
	_ = filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() {
			n := d.Name()
			if path != root && (skipped[n] || strings.HasPrefix(n, ".") || strings.HasPrefix(n, "_")) {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") {
			return nil
		}
		f, perr := parser.ParseFile(fset, path, nil, parser.SkipObjectResolution)
		if perr != nil || f == nil {
			return nil
		}
		rel, _ := filepath.Rel(root, path)
		rel = filepath.ToSlash(rel)
		out.Files = append(out.Files, rel)
		add := func(name, kind, parent string, from, to token.Pos) {
			if name == "" || name == "_" {
				return
			}
			a, b := fset.Position(from), fset.Position(to)
			out.Items = append(out.Items, item{name, kind, parent, rel, a.Line, a.Column, b.Line, b.Column})
		}
		fields := func(parent string, fl *ast.FieldList, kind string) {
			if fl == nil {
				return
			}
			for _, fd := range fl.List {
				for _, n := range fd.Names {
					add(n.Name, kind, parent, fd.Pos(), fd.End())
				}
			}
		}
		for _, decl := range f.Decls {
			switch d := decl.(type) {
			case *ast.FuncDecl:
				parent := ""
				if d.Recv != nil && len(d.Recv.List) > 0 {
					parent = typeName(d.Recv.List[0].Type)
				}
				add(d.Name.Name, "fn", parent, d.Pos(), d.End())
			case *ast.GenDecl:
				for _, spec := range d.Specs {
					switch s := spec.(type) {
					case *ast.TypeSpec:
						add(s.Name.Name, "type", "", s.Pos(), s.End())
						switch t := s.Type.(type) {
						case *ast.StructType:
							fields(s.Name.Name, t.Fields, "field")
						case *ast.InterfaceType:
							fields(s.Name.Name, t.Methods, "fn")
						}
					case *ast.ValueSpec:
						kind := "var"
						if d.Tok == token.CONST {
							kind = "const"
						}
						for _, n := range s.Names {
							add(n.Name, kind, "", s.Pos(), s.End())
						}
					}
				}
			}
		}
		return nil
	})
	sort.Strings(out.Files)
	enc := json.NewEncoder(os.Stdout)
	if err := enc.Encode(out); err != nil {
		os.Exit(1)
	}
}
