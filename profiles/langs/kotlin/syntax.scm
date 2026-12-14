; Kotlin, read by tree-sitter (tak/core/syntax.py names the capture words).

; imports. The name is the PACKAGE: the last part always names a declaration (a class, a top-level function or
; property), and Capitalised parts before it are classes (`import a.b.Outer.Inner` -> a.b; full: the whole path)
; (a comment after the last import is inside its node: the wildcard is read from the text, not by position)
((import_header (identifier) @import.name) @import
 (#not-match? @import.name "`")
 (#not-match? @import "^import\\s+[\\w$.\\s]*\\*")
 (#set! name "^([\\w$]+(?:\\.[\\w$]+)*?)(?:\\.[A-Z][\\w$]*)*\\.[\\w$]+$"))
; `import a.b.*` -> a.b
((import_header (identifier) @import.name (wildcard_import)) @import
 (#not-match? @import.name "`")
 (#set! name "^([\\w$]+(?:\\.[\\w$]+)*?)(?:\\.[A-Z][\\w$]*)*$"))

; the file's own package
(package_header (identifier) @package)

; names other code uses (public by default: a private or protected one is left out): functions at the top or in
; a class, object or enum; properties at the top; classes, interfaces, objects, type aliases
(source_file (function_declaration . (modifiers)? @_m (simple_identifier) @decl.symbol)
 (#not-match? @_m "(^|\\s)(private|protected)(\\s|$)") (#match? @decl.symbol "^[A-Za-z_]"))
([(class_declaration (class_body (function_declaration . (modifiers)? @_m (simple_identifier) @decl.symbol)))
  (class_declaration (enum_class_body (function_declaration . (modifiers)? @_m (simple_identifier) @decl.symbol)))
  (object_declaration (class_body (function_declaration . (modifiers)? @_m (simple_identifier) @decl.symbol)))
  (companion_object (class_body (function_declaration . (modifiers)? @_m (simple_identifier) @decl.symbol)))]
 (#not-match? @_m "(^|\\s)(private|protected)(\\s|$)") (#match? @decl.symbol "^[A-Za-z_]"))
(source_file (property_declaration . (modifiers)? @_m (variable_declaration (simple_identifier) @decl.symbol))
 (#not-match? @_m "(^|\\s)(private|protected)(\\s|$)"))
([(class_declaration . (modifiers)? @_m (type_identifier) @decl.type)
  (object_declaration . (modifiers)? @_m (type_identifier) @decl.type)
  (type_alias . (modifiers)? @_m (type_identifier) @decl.type)]
 (#not-match? @_m "(^|\\s)(private|protected)(\\s|$)"))

; a class or an object: a declaration inside is its member (a companion object's members are its class's)
(class_declaration (type_identifier) @scope.name) @scope
(object_declaration (type_identifier) @scope.name) @scope

; test cases: a function marked @Test and the like (a `name in backticks` is read without them)
((function_declaration (modifiers [
   (annotation (user_type . (type_identifier) @_a .))
   (annotation (constructor_invocation (user_type . (type_identifier) @_a .)))
 ]) (simple_identifier) @test.name) @test
 (#any-of? @_a "Test" "ParameterizedTest" "RepeatedTest" "TestFactory"))

((source_file (function_declaration (simple_identifier) @_n) @main) (#eq? @_n "main"))

; items (the target side): declarations at the top or in a class, object or companion body (not in a function
; body or an anonymous object); a secondary constructor is a fn named after its class; `const val` is a const
(source_file [
   (function_declaration (simple_identifier) @name (function_body)? @body) @item.fn
   (class_declaration (type_identifier) @name) @item.type
   (object_declaration (type_identifier) @name) @item.type
   (type_alias (type_identifier) @name) @item.type
 ])
([(class_declaration (class_body [
    (function_declaration (simple_identifier) @name (function_body)? @body) @item.fn
    (class_declaration (type_identifier) @name) @item.type
    (object_declaration (type_identifier) @name) @item.type
    (companion_object (type_identifier) @name) @item.type
  ]))
  (class_declaration (enum_class_body [
    (function_declaration (simple_identifier) @name (function_body)? @body) @item.fn
    (class_declaration (type_identifier) @name) @item.type
    (object_declaration (type_identifier) @name) @item.type
    (companion_object (type_identifier) @name) @item.type
  ]))
  (object_declaration (class_body [
    (function_declaration (simple_identifier) @name (function_body)? @body) @item.fn
    (class_declaration (type_identifier) @name) @item.type
    (object_declaration (type_identifier) @name) @item.type
  ]))
  (companion_object (class_body [
    (function_declaration (simple_identifier) @name (function_body)? @body) @item.fn
    (class_declaration (type_identifier) @name) @item.type
    (object_declaration (type_identifier) @name) @item.type
  ]))])
((source_file (property_declaration . (modifiers)? @_m (variable_declaration (simple_identifier) @name)) @item.var)
 (#not-match? @_m "(^|\\s)const(\\s|$)"))
([(class_declaration (class_body (property_declaration . (modifiers)? @_m
    (variable_declaration (simple_identifier) @name)) @item.field))
  (class_declaration (enum_class_body (property_declaration . (modifiers)? @_m
    (variable_declaration (simple_identifier) @name)) @item.field))
  (object_declaration (class_body (property_declaration . (modifiers)? @_m
    (variable_declaration (simple_identifier) @name)) @item.field))
  (companion_object (class_body (property_declaration . (modifiers)? @_m
    (variable_declaration (simple_identifier) @name)) @item.field))]
 (#not-match? @_m "(^|\\s)const(\\s|$)"))
((property_declaration (modifiers) @_m (variable_declaration (simple_identifier) @name)) @item.const
 (#match? @_m "(^|\\s)const(\\s|$)"))
(class_declaration (type_identifier) @name (class_body (secondary_constructor) @item.fn))
(class_declaration (primary_constructor (class_parameter (binding_pattern_kind) (simple_identifier) @name) @item.field))
(enum_class_body (enum_entry (simple_identifier) @name) @item.variant)
