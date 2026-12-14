; C++, read by tree-sitter (tak/core/syntax.py names the capture words). C's headers (.h) are read by these queries
; too. The parser reads both branches of an #if and does not expand macros: a name a macro makes is not found, and a
; macro word in front of a class name (`class API Foo final : Base {`) can break the class (see the pattern below).
((preproc_include path: (string_literal) @import.name) @import (#set! form "q"))
((preproc_include path: (system_lib_string) @import.name) @import (#set! form "a"))

; names a header declares for other code. symbols: functions (not static; a member function, static or not, is the
; class's symbol) and methods (a plain name, not
; `Class::name`), extern variables. A macro word in front (`ZEND_API zend_string *f(void);`) makes the parser read
; `zend_string *f` as a qualified name with a `::` that is not written: a qualified name with no `::` is a plain one
((declaration declarator: [
   (function_declarator declarator: [(identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @decl.symbol)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @decl.symbol))])) @_q
 ]) @_d
 (#not-match? @_d "^[^(]*\\bstatic\\b") (#not-match? @_q "::"))
((field_declaration declarator: [
   (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @decl.symbol)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @decl.symbol))])) @_q
 ]) @_d
 (#not-match? @_q "::"))
; a macro word before a member whose type is qualified (`INI_API std::string Get(...) const;`): the parser reads
; `INI_API std` as a field and the rest as a bit-field width; the call in it is the member's name
((field_declaration type: (type_identifier) @_m (bitfield_clause (ERROR (call_expression function: (identifier) @decl.symbol))))
 (#match? @_m "^[A-Z][A-Z0-9_]*$"))
((field_declaration type: (type_identifier) @_m
   (bitfield_clause (binary_expression right: (call_expression function: (identifier) @decl.symbol))))
 (#match? @_m "^[A-Z][A-Z0-9_]*$"))
((function_definition type: (_) declarator: [
   (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @decl.symbol (field_identifier) @decl.symbol (qualified_identifier name: (identifier) @decl.symbol) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @decl.symbol)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @decl.symbol))])) @_q
 ]) @_d
 (#not-match? @_d "^[^(]*\\bstatic\\b") (#not-match? @_q "::"))
((declaration (storage_class_specifier) @_s declarator: [
   (identifier) @decl.symbol
   (array_declarator declarator: (identifier) @decl.symbol)
   (pointer_declarator declarator: (identifier) @decl.symbol)
   (pointer_declarator declarator: (array_declarator declarator: (identifier) @decl.symbol))
   (init_declarator declarator: (identifier) @decl.symbol)
   (qualified_identifier name: [(identifier) @decl.symbol (pointer_type_declarator declarator: (type_identifier) @decl.symbol)]) @_q
   (array_declarator declarator: (qualified_identifier name: (identifier) @decl.symbol) @_q)
 ]) (#eq? @_s "extern") (#not-match? @_q "::"))
(linkage_specification body: (declaration declarator: [
   (identifier) @decl.symbol
   (array_declarator declarator: (identifier) @decl.symbol)
   (pointer_declarator declarator: (identifier) @decl.symbol)
 ]))
; types: static (inline) functions, macros, typedefs, `using X =`, class / struct / union / enum with a body
((declaration declarator: [
   (function_declarator declarator: [(identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @decl.type)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @decl.type))])) @_q
 ]) @_d
 (#match? @_d "^[^(]*\\bstatic\\b") (#not-match? @_q "::"))
((function_definition declarator: [
   (function_declarator declarator: [(identifier) @decl.type (field_identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.type (field_identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @decl.type (field_identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @decl.type (field_identifier) @decl.type (qualified_identifier name: (identifier) @decl.type) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @decl.type)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @decl.type))])) @_q
 ]) @_d
 (#match? @_d "^[^(]*\\bstatic\\b") (#not-match? @_q "::"))
(preproc_def name: (identifier) @decl.type)
(preproc_function_def name: (identifier) @decl.type)
(type_definition declarator: [
   (type_identifier) @decl.type
   (pointer_declarator declarator: (type_identifier) @decl.type)
   (array_declarator declarator: (type_identifier) @decl.type)
   (function_declarator declarator: (parenthesized_declarator (pointer_declarator declarator: (type_identifier) @decl.type)))
   (pointer_declarator declarator: (function_declarator declarator: (parenthesized_declarator (pointer_declarator declarator: (type_identifier) @decl.type))))
 ])
(alias_declaration name: (type_identifier) @decl.type)
(class_specifier name: (type_identifier) @decl.type body: (field_declaration_list))
(struct_specifier name: (type_identifier) @decl.type body: (field_declaration_list))
(union_specifier name: (type_identifier) @decl.type body: (field_declaration_list))
(enum_specifier name: (type_identifier) @decl.type body: (enumerator_list))
; `class API Foo {`: the parser reads API as the class and Foo as a function; an upper-case word there is a macro
; (and an upper-case word in Foo's place is a second macro: see below)
((function_definition type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
   (union_specifier name: (type_identifier) @_m)
 ] declarator: [(identifier) (field_identifier)] @decl.type body: (compound_statement))
 (#match? @_m "^[A-Z][A-Z0-9_]*$") (#not-match? @decl.type "^[A-Z][A-Z0-9_]*$"))
; two macro words: `class MOZ_A MOZ_B Foo final : Base ...` (Foo is the first word of what the parser could not read)
((function_definition type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
   (union_specifier name: (type_identifier) @_m)
 ] declarator: [(identifier) (field_identifier)] @_m2 . (ERROR . (identifier) @decl.type)
  body: (compound_statement)) (#match? @_m "^[A-Z][A-Z0-9_]*$") (#match? @_m2 "^[A-Z][A-Z0-9_]*$"))
; a macro word and `final`: `class API Foo final {` reads as a declaration of `final` whose type is the class API,
; with Foo left over
((declaration type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
 ] . (ERROR . (identifier) @decl.type)) (#match? @_m "^[A-Z][A-Z0-9_]*$"))

; a class-like body: a declaration inside is its member (Class::name)
(class_specifier name: (type_identifier) @scope.name body: (field_declaration_list)) @scope
(struct_specifier name: (type_identifier) @scope.name body: (field_declaration_list)) @scope
(union_specifier name: (type_identifier) @scope.name body: (field_declaration_list)) @scope
(enum_specifier name: (type_identifier) @scope.name body: (enumerator_list)) @scope
((function_definition type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
   (union_specifier name: (type_identifier) @_m)
 ] declarator: [(identifier) (field_identifier)] @scope.name body: (compound_statement)) @scope
 (#match? @_m "^[A-Z][A-Z0-9_]*$") (#not-match? @scope.name "^[A-Z][A-Z0-9_]*$"))
((function_definition type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
   (union_specifier name: (type_identifier) @_m)
 ] declarator: [(identifier) (field_identifier)] @_m2 . (ERROR . (identifier) @scope.name)
  body: (compound_statement)) @scope (#match? @_m "^[A-Z][A-Z0-9_]*$") (#match? @_m2 "^[A-Z][A-Z0-9_]*$"))

; C linkage: a block `extern "C" { ... }` (also the one an `#ifdef __cplusplus` guard opens) or one line
; `extern "C" int f(void);`
((linkage_specification value: (string_literal (string_content) @_l)) @linkage (#eq? @_l "C") (#set! linkage "c"))

; test cases: GoogleTest TEST(Suite, Name) (the name is "Suite, Name"), Catch2 / doctest TEST_CASE("name") and
; TEST_CASE_METHOD(Fixture, "name"), Boost BOOST_AUTO_TEST_CASE(name), a void / int / bool function named test...
; (a case is a function_declarator alone when an #if inside the body broke the definition, and a call when a name
; is no identifier: `TEST(Atoms, 16vs8)`)
((function_declarator declarator: (identifier) @_m parameters: (parameter_list .
   (parameter_declaration type: (type_identifier) @test.name) . (parameter_declaration type: (type_identifier) @test.name) .)) @test
 (#any-of? @_m "TEST" "TEST_F" "TEST_P" "TYPED_TEST" "TYPED_TEST_P") (#set! join ", "))
((call_expression function: (identifier) @_m arguments: (argument_list . (identifier) @test.name . [(identifier) (user_defined_literal)] @test.name .)) @test
 (#any-of? @_m "TEST" "TEST_F" "TEST_P" "TYPED_TEST" "TYPED_TEST_P") (#set! join ", "))
((call_expression function: (identifier) @_m arguments: (argument_list . (string_literal) @test.name)) @test
 (#any-of? @_m "TEST_CASE" "SCENARIO" "TEST_CASE_METHOD"))
((call_expression function: (identifier) @_m arguments: (argument_list . (identifier) . (string_literal) @test.name)) @test
 (#any-of? @_m "TEST_CASE" "SCENARIO" "TEST_CASE_METHOD"))
((function_declarator declarator: (identifier) @_m parameters: (parameter_list .
   (parameter_declaration type: (type_identifier) @test.name))) @test
 (#any-of? @_m "BOOST_AUTO_TEST_CASE" "BOOST_FIXTURE_TEST_CASE"))
((function_definition type: (primitive_type) @_t declarator: (function_declarator declarator: [(identifier) (field_identifier)] @test.name)) @test
 (#any-of? @_t "void" "int" "bool") (#match? @test.name "^test"))

((function_definition type: (primitive_type) @_t declarator: (function_declarator declarator: (identifier) @_n)) @main
 (#eq? @_n "main") (#any-of? @_t "int" "void"))

; items (the target side). Functions: a plain name, a method's own name (its class: the scope around it, or the
; `Class::` it is defined with), an operator or a destructor. A definition with no type outside a class is a
; macro's call (`TEST(a, b) { }`), not a function
(field_declaration_list (function_definition !type declarator: (function_declarator declarator: [(identifier) (destructor_name)] @name)
  body: (compound_statement) @body) @item.fn)
; (a qualified name with no `::` written is a plain name after a macro word: see the names a header declares)
((function_definition type: (_) declarator: [
   (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @name)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @name))])) @_q
 ] body: (compound_statement) @body) @item.fn (#not-match? @_q "::"))
((function_definition declarator: [
   (function_declarator declarator: [
   (qualified_identifier scope: [(namespace_identifier) @parent (template_type name: (type_identifier) @parent)] name: [(identifier) (operator_name) (destructor_name)] @name)
   (qualified_identifier name: (qualified_identifier scope: [(namespace_identifier) @parent (template_type name: (type_identifier) @parent)] name: [(identifier) (operator_name) (destructor_name)] @name))
 ] @_q)
   (pointer_declarator declarator: (function_declarator declarator: [
   (qualified_identifier scope: [(namespace_identifier) @parent (template_type name: (type_identifier) @parent)] name: [(identifier) (operator_name) (destructor_name)] @name)
   (qualified_identifier name: (qualified_identifier scope: [(namespace_identifier) @parent (template_type name: (type_identifier) @parent)] name: [(identifier) (operator_name) (destructor_name)] @name))
 ] @_q))
   (reference_declarator (function_declarator declarator: [
   (qualified_identifier scope: [(namespace_identifier) @parent (template_type name: (type_identifier) @parent)] name: [(identifier) (operator_name) (destructor_name)] @name)
   (qualified_identifier name: (qualified_identifier scope: [(namespace_identifier) @parent (template_type name: (type_identifier) @parent)] name: [(identifier) (operator_name) (destructor_name)] @name))
 ] @_q))
 ] body: (compound_statement) @body) @item.fn (#match? @_q "::"))
((declaration declarator: [
   (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q])
   (pointer_declarator declarator: (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q]))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q])))
   (reference_declarator (function_declarator declarator: [(identifier) @name (field_identifier) @name (operator_name) @name (destructor_name) @name (qualified_identifier name: (identifier) @name) @_q]))
   (qualified_identifier name: (pointer_type_declarator declarator: [(function_declarator declarator: (type_identifier) @name)
     (pointer_declarator declarator: (function_declarator declarator: (type_identifier) @name))])) @_q
 ]) @item.fn (#not-match? @_q "::"))
(field_declaration declarator: [
   (function_declarator declarator: [(field_identifier) (operator_name) (destructor_name)] @name)
   (pointer_declarator declarator: (function_declarator declarator: [(field_identifier) (operator_name)] @name))
   (reference_declarator (function_declarator declarator: [(field_identifier) (operator_name)] @name))
 ]) @item.fn
(class_specifier name: (type_identifier) @name body: (field_declaration_list) @body) @item.type
((function_definition type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
   (union_specifier name: (type_identifier) @_m)
 ] declarator: [(identifier) (field_identifier)] @name body: (compound_statement) @body) @item.type
 (#match? @_m "^[A-Z][A-Z0-9_]*$") (#not-match? @name "^[A-Z][A-Z0-9_]*$"))
((function_definition type: [
   (class_specifier name: (type_identifier) @_m) (struct_specifier name: (type_identifier) @_m)
   (union_specifier name: (type_identifier) @_m)
 ] declarator: [(identifier) (field_identifier)] @_m2 . (ERROR . (identifier) @name)
  body: (compound_statement) @body) @item.type (#match? @_m "^[A-Z][A-Z0-9_]*$") (#match? @_m2 "^[A-Z][A-Z0-9_]*$"))
(struct_specifier name: (type_identifier) @name body: (field_declaration_list) @body) @item.type
(union_specifier name: (type_identifier) @name body: (field_declaration_list) @body) @item.type
(enum_specifier name: (type_identifier) @name body: (enumerator_list) @body) @item.type
(type_definition declarator: [
   (type_identifier) @name
   (pointer_declarator declarator: (type_identifier) @name)
   (array_declarator declarator: (type_identifier) @name)
   (function_declarator declarator: (parenthesized_declarator (pointer_declarator declarator: (type_identifier) @name)))
 ]) @item.type
(alias_declaration name: (type_identifier) @name) @item.type
(namespace_definition name: [(namespace_identifier) (nested_namespace_specifier)] @name) @item.module
(preproc_def name: (identifier) @name) @item.macro
(preproc_function_def name: (identifier) @name) @item.macro
; variables at file or namespace level (`int limit = 3;`, `extern int limit;`)
(translation_unit (declaration declarator: [
   (identifier) @name
   (init_declarator declarator: (identifier) @name)
   (array_declarator declarator: (identifier) @name)
   (init_declarator declarator: (array_declarator declarator: (identifier) @name))
   (pointer_declarator declarator: (identifier) @name)
   (init_declarator declarator: (pointer_declarator declarator: (identifier) @name))
 ]) @item.var)
(declaration_list (declaration declarator: [
   (identifier) @name
   (init_declarator declarator: (identifier) @name)
   (array_declarator declarator: (identifier) @name)
   (init_declarator declarator: (array_declarator declarator: (identifier) @name))
   (pointer_declarator declarator: (identifier) @name)
   (init_declarator declarator: (pointer_declarator declarator: (identifier) @name))
 ]) @item.var)
(enumerator name: (identifier) @name) @item.variant
(field_declaration declarator: [
   (field_identifier) @name
   (pointer_declarator declarator: (field_identifier) @name)
   (reference_declarator (field_identifier) @name)
   (array_declarator declarator: (field_identifier) @name)
 ]) @item.field
