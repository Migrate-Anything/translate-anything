; Java, read by tree-sitter (tak/core/syntax.py names the capture words).

; imports. The name is the PACKAGE, not the class: the last part always names a declaration, and Capitalised parts
; before it are classes (`import a.b.Outer.Inner;`, `import static a.b.C.m;` -> a.b; full: the whole path)
((import_declaration (scoped_identifier) @import.name .) @import
 (#set! name "^([\\w$]+(?:\\.[\\w$]+)*?)(?:\\.[A-Z][\\w$]*)*\\.[\\w$]+$"))
; `import a.b.*;` -> a.b; `import a.b.Outer.*;` -> a.b (full a.b.Outer)
((import_declaration [(scoped_identifier) (identifier)] @import.name (asterisk)) @import
 (#set! name "^([\\w$]+(?:\\.[\\w$]+)*?)(?:\\.[A-Z][\\w$]*)*$"))

; the file's own package
(package_declaration [(scoped_identifier) (identifier)] @package)

; names other code uses: public or protected methods and fields (a constructor is its class), every type
(method_declaration (modifiers ["public" "protected"]) name: (identifier) @decl.symbol)
(field_declaration (modifiers ["public" "protected"]) declarator: (variable_declarator name: (identifier) @decl.symbol))
(constant_declaration (modifiers ["public" "protected"]) declarator: (variable_declarator name: (identifier) @decl.symbol))
(annotation_type_element_declaration (modifiers ["public" "protected"]) name: (identifier) @decl.symbol)
(class_declaration name: (identifier) @decl.type)
(interface_declaration name: (identifier) @decl.type)
(enum_declaration name: (identifier) @decl.type)
(record_declaration name: (identifier) @decl.type)
(annotation_type_declaration name: (identifier) @decl.type)

(class_declaration name: (identifier) @scope.name) @scope
(interface_declaration name: (identifier) @scope.name) @scope
(enum_declaration name: (identifier) @scope.name) @scope
(record_declaration name: (identifier) @scope.name) @scope
(annotation_type_declaration name: (identifier) @scope.name) @scope

; test cases: a method marked @Test (JUnit 4 and 5, TestNG) and the like; a JUnit 3 `public void test...()`
((method_declaration (modifiers [(marker_annotation name: (identifier) @_a) (annotation name: (identifier) @_a)])
   name: (identifier) @test.name) @test
 (#any-of? @_a "Test" "ParameterizedTest" "RepeatedTest" "TestFactory" "TestTemplate"))
((method_declaration (modifiers) @_m !type_parameters type: (void_type) name: (identifier) @test.name) @test
 (#match? @test.name "^test")
 (#match? @_m "(^|\\n)[ \\t]*public$")
 (#not-match? @_m "@(Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\\b"))

((method_declaration (modifiers) @_m name: (identifier) @_n) @main (#eq? @_n "main") (#match? @_m "\\bstatic\\b"))

; items (the target side), as the JDK's parser gives them (profiles/targets/java/symbols/TakSymbols.java): types
; at the top or in a type; members of a type's own body (not of an anonymous class or an enum constant's body);
; a constructor is a fn named after its class; an enum's constants are variants, a record's components fields
(program [
   (class_declaration name: (identifier) @name)
   (interface_declaration name: (identifier) @name)
   (enum_declaration name: (identifier) @name)
   (record_declaration name: (identifier) @name)
   (annotation_type_declaration name: (identifier) @name)
 ] @item.type)
([(class_declaration name: (identifier) @parent body: (class_body [
    (class_declaration name: (identifier) @name) @item.type
    (interface_declaration name: (identifier) @name) @item.type
    (enum_declaration name: (identifier) @name) @item.type
    (record_declaration name: (identifier) @name) @item.type
    (annotation_type_declaration name: (identifier) @name) @item.type
    (method_declaration name: (identifier) @name body: (block)? @body) @item.fn
    (constructor_declaration name: (identifier) @name body: (constructor_body) @body) @item.fn
    (field_declaration declarator: (variable_declarator name: (identifier) @name)) @item.field
  ]))
  (record_declaration name: (identifier) @parent body: (class_body [
    (class_declaration name: (identifier) @name) @item.type
    (interface_declaration name: (identifier) @name) @item.type
    (enum_declaration name: (identifier) @name) @item.type
    (record_declaration name: (identifier) @name) @item.type
    (annotation_type_declaration name: (identifier) @name) @item.type
    (method_declaration name: (identifier) @name body: (block)? @body) @item.fn
    (constructor_declaration name: (identifier) @name body: (constructor_body) @body) @item.fn
    (compact_constructor_declaration name: (identifier) @name body: (block) @body) @item.fn
    (field_declaration declarator: (variable_declarator name: (identifier) @name)) @item.field
  ]))
  (enum_declaration name: (identifier) @parent body: (enum_body (enum_body_declarations [
    (class_declaration name: (identifier) @name) @item.type
    (interface_declaration name: (identifier) @name) @item.type
    (enum_declaration name: (identifier) @name) @item.type
    (record_declaration name: (identifier) @name) @item.type
    (annotation_type_declaration name: (identifier) @name) @item.type
    (method_declaration name: (identifier) @name body: (block)? @body) @item.fn
    (constructor_declaration name: (identifier) @name body: (constructor_body) @body) @item.fn
    (field_declaration declarator: (variable_declarator name: (identifier) @name)) @item.field
  ])))
  (interface_declaration name: (identifier) @parent body: (interface_body [
    (class_declaration name: (identifier) @name) @item.type
    (interface_declaration name: (identifier) @name) @item.type
    (enum_declaration name: (identifier) @name) @item.type
    (record_declaration name: (identifier) @name) @item.type
    (annotation_type_declaration name: (identifier) @name) @item.type
    (method_declaration name: (identifier) @name body: (block)? @body) @item.fn
    (constant_declaration declarator: (variable_declarator name: (identifier) @name)) @item.field
  ]))
  (annotation_type_declaration name: (identifier) @parent body: (annotation_type_body [
    (class_declaration name: (identifier) @name) @item.type
    (interface_declaration name: (identifier) @name) @item.type
    (enum_declaration name: (identifier) @name) @item.type
    (annotation_type_declaration name: (identifier) @name) @item.type
    (annotation_type_element_declaration name: (identifier) @name) @item.fn
    (constant_declaration declarator: (variable_declarator name: (identifier) @name)) @item.field
  ]))])
(enum_declaration name: (identifier) @parent body: (enum_body (enum_constant name: (identifier) @name) @item.variant))
(record_declaration name: (identifier) @parent parameters: (formal_parameters
   (formal_parameter name: (identifier) @name) @item.field))
