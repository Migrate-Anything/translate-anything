; Dart, read by tree-sitter (tak/core/syntax.py names the capture words).

; import, export and part: the path, `package:` dropped (`import 'package:x/y.dart'` -> x/y.dart; `dart:io`).
; A path with no scheme (`src/fmt.dart`) is a file from the importer's folder: form "r", so it is never read as a
; package's path though it may start with a package's name. A conditional import's other paths are not read.
((library_import (import_specification (configurable_uri . (uri (string_literal) @import.name)))) @import
 (#match? @import.name "^r?['\"]+[A-Za-z][A-Za-z0-9+.-]*:") (#set! name "^(?:package:)?(.+)$"))
((library_import (import_specification (configurable_uri . (uri (string_literal) @import.name)))) @import
 (#not-match? @import.name "^r?['\"]+[A-Za-z][A-Za-z0-9+.-]*:") (#set! form "r"))
((library_export (configurable_uri . (uri (string_literal) @import.name))) @import
 (#match? @import.name "^r?['\"]+[A-Za-z][A-Za-z0-9+.-]*:") (#set! name "^(?:package:)?(.+)$"))
((library_export (configurable_uri . (uri (string_literal) @import.name))) @import
 (#not-match? @import.name "^r?['\"]+[A-Za-z][A-Za-z0-9+.-]*:") (#set! form "r"))
((part_directive (uri (string_literal) @import.name)) @import
 (#match? @import.name "^r?['\"]+[A-Za-z][A-Za-z0-9+.-]*:") (#set! name "^(?:package:)?(.+)$"))
((part_directive (uri (string_literal) @import.name)) @import
 (#not-match? @import.name "^r?['\"]+[A-Za-z][A-Za-z0-9+.-]*:") (#set! form "r"))

; names other code uses (public: no leading `_`): functions with a body at the top and methods of a top-level
; class, mixin, enum or extension; variables declared final, const, var or late at the top; every public type
((program (function_signature name: (identifier) @decl.symbol) . (function_body))
 (#match? @decl.symbol "^[a-zA-Z]"))
([(class_body (method_signature (function_signature name: (identifier) @decl.symbol)) . (function_body))
  (enum_body (method_signature (function_signature name: (identifier) @decl.symbol)) . (function_body))
  (extension_body (method_signature (function_signature name: (identifier) @decl.symbol)) . (function_body))]
 (#match? @decl.symbol "^[a-zA-Z]"))
((program (static_final_declaration_list (static_final_declaration . (identifier) @decl.symbol)))
 (#match? @decl.symbol "^[a-zA-Z]"))
((program [(inferred_type) "late"] . (_)? . (initialized_identifier_list
   (initialized_identifier . (identifier) @decl.symbol (_))))
 (#match? @decl.symbol "^[a-zA-Z]"))
([(class_definition name: (identifier) @decl.type)
  (mixin_declaration (identifier) @decl.type)
  (enum_declaration name: (identifier) @decl.type)
  (extension_declaration name: (identifier) @decl.type)
  (type_alias . (type_identifier) @decl.type)]
 (#match? @decl.type "^[A-Z]"))

(class_definition name: (identifier) @scope.name) @scope
(mixin_declaration (identifier) @scope.name) @scope
(enum_declaration name: (identifier) @scope.name) @scope
(extension_declaration name: (identifier) @scope.name) @scope

; test cases: test('name', ...) and testWidgets('name', ...) (package:test, flutter_test); a name of several
; adjacent strings over lines is left out (it is one node: its text is not the name)
((expression_statement (identifier) @_f . (selector (argument_part (arguments . (argument (string_literal) @test.name)))))
 @test (#any-of? @_f "test" "testWidgets") (#not-match? @test.name "^('''|\"\"\"|r)|\\n"))

((program (function_signature name: (identifier) @_n) @main) (#eq? @_n "main"))

; items (the target side). A function's signature and its body are two nodes: the item is the signature, @body
; the body after it. Top-level functions, getters, setters and variables; members of a class, mixin, enum or
; extension (methods, getters, setters, constructors named after their class, fields); an enum's values
(program [
   (function_signature name: (identifier) @name) @item.fn
   (getter_signature name: (identifier) @name) @item.fn
   (setter_signature name: (identifier) @name) @item.fn
 ] . (function_body)? @body)
(program (static_final_declaration_list (static_final_declaration . (identifier) @name) @item.var))
(program (initialized_identifier_list (initialized_identifier . (identifier) @name) @item.var))
([
  (class_body (method_signature [
     (function_signature name: (identifier) @name)
     (getter_signature name: (identifier) @name)
     (setter_signature name: (identifier) @name)
     (constructor_signature . name: (identifier) @name)
     (factory_constructor_signature . (identifier) @name)
   ]) @item.fn . (function_body)? @body)
  (enum_body (method_signature [
     (function_signature name: (identifier) @name)
     (getter_signature name: (identifier) @name)
     (setter_signature name: (identifier) @name)
     (constructor_signature . name: (identifier) @name)
     (factory_constructor_signature . (identifier) @name)
   ]) @item.fn . (function_body)? @body)
  (extension_body (method_signature [
     (function_signature name: (identifier) @name)
     (getter_signature name: (identifier) @name)
     (setter_signature name: (identifier) @name)
     (constructor_signature . name: (identifier) @name)
     (factory_constructor_signature . (identifier) @name)
   ]) @item.fn . (function_body)? @body)])
([
  (class_body (declaration [
     (function_signature name: (identifier) @name)
     (getter_signature name: (identifier) @name)
     (setter_signature name: (identifier) @name)
     (constructor_signature . name: (identifier) @name)
     (factory_constructor_signature . (identifier) @name)
     (redirecting_factory_constructor_signature . (identifier) @name)
   ]) @item.fn)
  (enum_body (declaration [
     (function_signature name: (identifier) @name)
     (getter_signature name: (identifier) @name)
     (setter_signature name: (identifier) @name)
     (constructor_signature . name: (identifier) @name)
     (factory_constructor_signature . (identifier) @name)
     (redirecting_factory_constructor_signature . (identifier) @name)
   ]) @item.fn)
  (extension_body (declaration [
     (function_signature name: (identifier) @name)
     (getter_signature name: (identifier) @name)
     (setter_signature name: (identifier) @name)
     (constructor_signature . name: (identifier) @name)
     (factory_constructor_signature . (identifier) @name)
     (redirecting_factory_constructor_signature . (identifier) @name)
   ]) @item.fn)])
([
  (class_body (declaration [
     (initialized_identifier_list (initialized_identifier . (identifier) @name))
     (static_final_declaration_list (static_final_declaration . (identifier) @name))
     (identifier_list (identifier) @name)
   ]) @item.field)
  (enum_body (declaration [
     (initialized_identifier_list (initialized_identifier . (identifier) @name))
     (static_final_declaration_list (static_final_declaration . (identifier) @name))
     (identifier_list (identifier) @name)
   ]) @item.field)
  (extension_body (declaration [
     (initialized_identifier_list (initialized_identifier . (identifier) @name))
     (static_final_declaration_list (static_final_declaration . (identifier) @name))
     (identifier_list (identifier) @name)
   ]) @item.field)])
(class_definition name: (identifier) @name) @item.type
(mixin_declaration (identifier) @name) @item.type
(enum_declaration name: (identifier) @name) @item.type
(extension_declaration name: (identifier) @name) @item.type
(type_alias . (type_identifier) @name) @item.type
(enum_constant name: (identifier) @name) @item.variant
