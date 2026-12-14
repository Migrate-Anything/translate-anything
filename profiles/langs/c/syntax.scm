; C, read by tree-sitter (tak/core/syntax.py names the capture words). The parser reads both branches of an #if and
; does not expand macros: a name a macro makes (`ZEND_FUNCTION(x)`) is not found.
((preproc_include path: (string_literal) @import.name) @import (#set! form "q"))
((preproc_include path: (system_lib_string) @import.name) @import (#set! form "a"))

; names a header declares for other code. symbols: functions (not static), extern variables
; (a keyword the parser took for a type, `else f(x);` in a body, declares nothing)
((declaration type: (_) @_t declarator: [
   (function_declarator declarator: (identifier) @decl.symbol)
   (pointer_declarator declarator: (function_declarator declarator: (identifier) @decl.symbol))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: (identifier) @decl.symbol)))
 ]) @_d (#not-match? @_d "^[^(]*\\bstatic\\b") (#not-match? @_t "^(else|return|case|goto|do|sizeof)$"))
((function_definition declarator: [
   (function_declarator declarator: (identifier) @decl.symbol)
   (pointer_declarator declarator: (function_declarator declarator: (identifier) @decl.symbol))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: (identifier) @decl.symbol)))
 ]) @_d (#not-match? @_d "^[^(]*\\bstatic\\b"))
((declaration (storage_class_specifier) @_s declarator: [
   (identifier) @decl.symbol
   (array_declarator declarator: (identifier) @decl.symbol)
   (pointer_declarator declarator: (identifier) @decl.symbol)
   (init_declarator declarator: (identifier) @decl.symbol)
 ]) (#eq? @_s "extern"))
; a macro before the type (`ZEND_API zend_result f(...);`, `extern ZEND_API T *x;`): the parser reads `ZEND_API
; zend_result;` with a made-up `;`, then the rest as an expression
((declaration (MISSING)) . (expression_statement (call_expression function: (identifier) @decl.symbol)))
((declaration (MISSING)) . (expression_statement (pointer_expression argument: [
   (identifier) @decl.symbol
   (call_expression function: (identifier) @decl.symbol)
 ])))
; types: static (inline) functions, macros, typedefs, struct / union / enum tags (they cross in the kept headers)
((declaration declarator: [
   (function_declarator declarator: (identifier) @decl.type)
   (pointer_declarator declarator: (function_declarator declarator: (identifier) @decl.type))
 ]) @_d (#match? @_d "^[^(]*\\bstatic\\b"))
((function_definition declarator: [
   (function_declarator declarator: (identifier) @decl.type)
   (pointer_declarator declarator: (function_declarator declarator: (identifier) @decl.type))
 ]) @_d (#match? @_d "^[^(]*\\bstatic\\b"))
(preproc_def name: (identifier) @decl.type)
(preproc_function_def name: (identifier) @decl.type)
(type_definition declarator: [
   (type_identifier) @decl.type
   (pointer_declarator declarator: (type_identifier) @decl.type)
   (array_declarator declarator: (type_identifier) @decl.type)
   (function_declarator declarator: (parenthesized_declarator (pointer_declarator declarator: (type_identifier) @decl.type)))
 ])
(struct_specifier name: (type_identifier) @decl.type body: (field_declaration_list))
(union_specifier name: (type_identifier) @decl.type body: (field_declaration_list))
(enum_specifier name: (type_identifier) @decl.type body: (enumerator_list))

(struct_specifier name: (type_identifier) @scope.name body: (field_declaration_list)) @scope
(union_specifier name: (type_identifier) @scope.name body: (field_declaration_list)) @scope
(enum_specifier name: (type_identifier) @scope.name body: (enumerator_list)) @scope

; test cases: a function named test..., check's START_TEST(name), TEST(name) / TEST_CASE(name)
((function_definition declarator: (function_declarator declarator: (identifier) @test.name)) @test
 (#match? @test.name "^test"))
((function_definition type: (type_identifier) @_m declarator: (parenthesized_declarator (identifier) @test.name)) @test
 (#eq? @_m "START_TEST"))
((function_definition declarator: (function_declarator declarator: (identifier) @_m
   parameters: (parameter_list . (parameter_declaration type: (type_identifier) @test.name) .))) @test
 (#any-of? @_m "TEST" "TEST_CASE"))

((function_definition declarator: (function_declarator declarator: (identifier) @_n)) @main (#eq? @_n "main"))

; items (the target side)
(function_definition declarator: [
   (function_declarator declarator: (identifier) @name)
   (pointer_declarator declarator: (function_declarator declarator: (identifier) @name))
   (pointer_declarator declarator: (pointer_declarator declarator: (function_declarator declarator: (identifier) @name)))
 ] body: (compound_statement) @body) @item.fn
(declaration declarator: [
   (function_declarator declarator: (identifier) @name)
   (pointer_declarator declarator: (function_declarator declarator: (identifier) @name))
 ]) @item.fn
(struct_specifier name: (type_identifier) @name body: (field_declaration_list) @body) @item.type
(union_specifier name: (type_identifier) @name body: (field_declaration_list) @body) @item.type
(enum_specifier name: (type_identifier) @name body: (enumerator_list) @body) @item.type
(type_definition declarator: [
   (type_identifier) @name
   (pointer_declarator declarator: (type_identifier) @name)
   (array_declarator declarator: (type_identifier) @name)
   (function_declarator declarator: (parenthesized_declarator (pointer_declarator declarator: (type_identifier) @name)))
 ]) @item.type
(preproc_def name: (identifier) @name) @item.macro
(preproc_function_def name: (identifier) @name) @item.macro
(translation_unit (declaration declarator: [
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
   (array_declarator declarator: (field_identifier) @name)
 ]) @item.field
