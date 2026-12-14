; Go, read by tree-sitter (tak/core/syntax.py names the capture words).
; imports: one per import spec, in a single line or a ( ) block; the name is the path
(import_spec path: [(interpreted_string_literal) (raw_string_literal)] @import.name) @import

; `name:` matches only the first of several names (`a, b = 1, 2`): the specs list their names unfielded
; names other packages can use: exported (capitalised) functions, methods, variables and constants at the top
; level; exported types
((source_file (function_declaration name: (identifier) @decl.symbol)) (#match? @decl.symbol "^[A-Z]"))
((source_file (method_declaration name: (field_identifier) @decl.symbol)) (#match? @decl.symbol "^[A-Z]"))
((source_file (var_declaration [(var_spec (identifier) @decl.symbol)
   (var_spec_list (var_spec (identifier) @decl.symbol))])) (#match? @decl.symbol "^[A-Z]"))
((source_file (const_declaration (const_spec (identifier) @decl.symbol))) (#match? @decl.symbol "^[A-Z]"))
((source_file (type_declaration [(type_spec name: (type_identifier) @decl.type) (type_alias name: (type_identifier) @decl.type)]))
 (#match? @decl.type "^[A-Z]"))

; a struct or an interface: its fields and methods are its members
(type_spec name: (type_identifier) @scope.name type: [(struct_type) (interface_type)]) @scope

; test cases: func TestX(t *testing.T) and func FuzzX(f *testing.F)
((function_declaration name: (identifier) @test.name parameters: (parameter_list . (parameter_declaration
   type: (pointer_type (qualified_type package: (package_identifier) @_p name: (type_identifier) @_t))))) @test
 (#match? @test.name "^(Test|Fuzz)") (#eq? @_p "testing") (#any-of? @_t "T" "F"))

; items (the target side). A method's parent is its receiver's type
(function_declaration name: (identifier) @name body: (block)? @body) @item.fn
(method_declaration receiver: (parameter_list (parameter_declaration type: [
   (type_identifier) @parent
   (pointer_type (type_identifier) @parent)
   (generic_type type: (type_identifier) @parent)
   (pointer_type (generic_type type: (type_identifier) @parent))
 ])) name: (field_identifier) @name body: (block)? @body) @item.fn
(method_elem name: (field_identifier) @name) @item.fn
(type_spec name: (type_identifier) @name) @item.type
(type_alias name: (type_identifier) @name) @item.type
(source_file (const_declaration (const_spec (identifier) @name) @item.const))
(source_file (var_declaration (var_spec (identifier) @name) @item.var))
(source_file (var_declaration (var_spec_list (var_spec (identifier) @name) @item.var)))
(field_declaration (field_identifier) @name) @item.field

; a program's entry function
((source_file (function_declaration name: (identifier) @_n) @main) (#eq? @_n "main"))
