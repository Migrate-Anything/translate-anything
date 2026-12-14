; Python, read by tree-sitter (tak/core/syntax.py names the capture words).
; Imports: the source scanner is python_ast (exact); these read a file ast cannot parse (Python 2).
(import_statement name: (dotted_name) @import.name) @import
(import_statement name: (aliased_import name: (dotted_name) @import.name)) @import
(import_from_statement module_name: (dotted_name) @import.name) @import
((import_from_statement module_name: (relative_import) @import.name) @import (#set! form "r"))

; names other code uses: top level only (a method is reached through its class)
(module (function_definition name: (identifier) @decl.symbol))
(module (decorated_definition definition: (function_definition name: (identifier) @decl.symbol)))
(module (expression_statement (assignment left: (identifier) @decl.symbol)))
(module (class_definition name: (identifier) @decl.type))
(module (decorated_definition definition: (class_definition name: (identifier) @decl.type)))

(class_definition name: (identifier) @scope.name) @scope

; test cases: a function or method whose name starts with test
((function_definition name: (identifier) @test.name) @test (#match? @test.name "^test"))

; items (the target side)
(function_definition name: (identifier) @name body: (block) @body) @item.fn
(class_definition name: (identifier) @name body: (block) @body) @item.type
(module (expression_statement (assignment left: (identifier) @name)) @item.var)
(class_definition body: (block (expression_statement (assignment left: (identifier) @name)) @item.field))

; a program's entry function, by habit: a module's `main` (a script calls it under `if __name__ == "__main__"`,
; a manifest names it as a script)
((module (function_definition name: (identifier) @_n) @main) (#eq? @_n "main"))
((module (decorated_definition definition: (function_definition name: (identifier) @_n)) @main) (#eq? @_n "main"))
