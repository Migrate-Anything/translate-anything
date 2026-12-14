; How the parser reads the language's code: tree-sitter queries (https://tree-sitter.github.io/tree-sitter/using-parsers/queries/)
; on the grammar named by lang.toml's [syntax] grammar. tak reads only these capture words (tak/core/syntax.py);
; a capture of your own starts with `_` (for a predicate: #eq? #match? #any-of? and their not- forms). Every part
; is optional: what is not written is not read, and an agent finds it its own way (slower).
; See profiles/langs/python/syntax.scm and profiles/langs/c/syntax.scm for whole examples.

; imports: @import the statement, @import.name what it names (quotes are dropped), @import.full a longer name the
; statement holds. Properties: form "q" (a quoted #include), "a" (an angle one), "r" (a relative import: looked
; for from the importer's folder only), "j" (a string joined to a folder the code computes, `__DIR__ . '/x.php'`:
; from the importer's folder, then the root; any other name that starts with `/` is a path of the machine);
; name: a regex on the captured text whose group 1 is the name (Java: the package of `a.b.Foo`)
; (import_statement name: (dotted_name) @import.name) @import

; the names a file declares for other code (an edge's surface between modules): @decl.symbol functions and
; variables, @decl.type types and macros. Usually top level only.
; (module (function_definition name: (identifier) @decl.symbol))
; (module (class_definition name: (identifier) @decl.type))

; a class-like body: a declaration inside is its member (@scope.name its name)
; (class_definition name: (identifier) @scope.name) @scope

; a block or line of another linkage (C++: extern "C"): property linkage
; ((linkage_specification) @linkage (#set! linkage "c"))

; the name a file gives its own code (Java's package, C#'s namespace)
; (package_declaration (scoped_identifier) @package)

; one test case (property join: how several @test.name of one case are joined)
; ((function_definition name: (identifier) @test.name) @test (#match? @test.name "^test"))

; items the code defines (the target side): @item.<kind> (fn type const var field variant module macro) with @name,
; optional @body (a function's body: an empty one is a stub) and @parent (else the innermost @scope)
; (function_definition name: (identifier) @name body: (block) @body) @item.fn

; a program's entry function
; ((function_definition declarator: (function_declarator declarator: (identifier) @_n)) @main (#eq? @_n "main"))
