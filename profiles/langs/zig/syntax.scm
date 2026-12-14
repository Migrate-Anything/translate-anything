; Zig, read by tree-sitter (tak/core/syntax.py names the capture words). In this grammar `pub` is a word just before
; the declaration (Decl), not inside it.
; imports: @import("name") anywhere
((SuffixExpr (BUILTINIDENTIFIER) @_b . (FnCallArguments . (ErrorUnionExpr (SuffixExpr . (STRINGLITERALSINGLE) @import.name .)) .))
 @import (#eq? @_b "@import"))

; names other files can use: `pub` functions (inline, export, extern too), `pub const` / `pub var`; a `pub const`
; that is a struct, enum, union, opaque or error set is a type
("pub" . (Decl (FnProto function: (IDENTIFIER) @decl.symbol)))
("pub" . (Decl (VarDecl variable_type_function: (IDENTIFIER) @decl.symbol "=" . (_) @_v))
 (#not-match? @_v "^((extern|packed)\\s+)?(struct|enum|union|opaque|error)\\b"))
("pub" . (Decl (VarDecl "const" variable_type_function: (IDENTIFIER) @decl.type "=" . (_) @_v))
 (#match? @_v "^((extern|packed)\\s+)?(struct|enum|union|opaque|error)\\b"))

; a container (`const S = struct { ... }`) or an error set: its fields, variants and functions are its members
((VarDecl variable_type_function: (IDENTIFIER) @scope.name "=" . (_) @_v) @scope
 (#match? @_v "^((extern|packed)\\s+)?(struct|enum|union|opaque|error)\\b"))

; test cases: test "name" { } and test name { } (a test with no name is no case)
((TestDecl [(STRINGLITERALSINGLE) (IDENTIFIER)] @test.name) @test (#not-eq? @test.name "\"\""))

; items (the target side)
(Decl (FnProto function: (IDENTIFIER) @name) (Block)? @body) @item.fn
((VarDecl "const" variable_type_function: (IDENTIFIER) @name "=" . (_) @_v) @item.type
 (#match? @_v "^((extern|packed)\\s+)?(struct|enum|union|opaque|error)\\b"))
(((Decl (VarDecl "const" variable_type_function: (IDENTIFIER) @name "=" . (_) @_v) @item.const))
 (#not-match? @_v "^((extern|packed)\\s+)?(struct|enum|union|opaque|error)\\b"))
(Decl (VarDecl "var" variable_type_function: (IDENTIFIER) @name) @item.var)
; fields; an enum's are its variants, as are an error set's names
((ContainerDecl (ContainerDeclType) @_k (ContainerField field_member: (IDENTIFIER) @name) @item.field) (#not-match? @_k "^enum"))
((ContainerDecl (ContainerDeclType) @_k (ContainerField . (ErrorUnionExpr (SuffixExpr . (IDENTIFIER) @name)) @item.field))
 (#not-match? @_k "^enum"))
((ContainerDecl (ContainerDeclType) @_k (ContainerField . (ErrorUnionExpr (SuffixExpr . (IDENTIFIER) @name)) @item.variant))
 (#match? @_k "^enum"))
(ErrorSetDecl field_constant: (IDENTIFIER) @name @item.variant)

; a program's entry function
((Decl (FnProto function: (IDENTIFIER) @_n)) @main (#eq? @_n "main"))
