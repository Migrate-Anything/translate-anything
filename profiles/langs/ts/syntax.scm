; TypeScript, read by tree-sitter (tak/core/syntax.py names the capture words). The same queries read .ts (grammar
; typescript) and .tsx / .vue (tsx: JSX, and a .vue <script> that may be plain JS); [syntax] regions cut the <script>.

; imports: import ... from 'x', export ... from 'x', import fs = require('x'), import('x'), require('x') and
; loader.require('x'), a string literal only
(import_statement source: (string) @import.name) @import
(export_statement source: (string) @import.name) @import
(import_require_clause source: (string) @import.name) @import
(call_expression function: (import) arguments: (arguments . (comment)* . (string) @import.name)) @import
((call_expression function: (identifier) @_f arguments: (arguments . (comment)* . (string) @import.name)) @import
 (#eq? @_f "require"))
((call_expression function: (member_expression property: (property_identifier) @_f)
   arguments: (arguments . (comment)* . (string) @import.name)) @import (#eq? @_f "require"))

; names other code uses. symbols: exported functions and variables (at any depth: in a namespace too), top-level
; functions and variables (a variable set to require(...) is an import, not a name), exports.x = ...
(export_statement declaration: [
   (function_declaration name: (identifier) @decl.symbol)
   (generator_function_declaration name: (identifier) @decl.symbol)
   (function_signature name: (identifier) @decl.symbol)
   (ambient_declaration (function_signature name: (identifier) @decl.symbol))
   (lexical_declaration (variable_declarator name: (identifier) @decl.symbol))
   (variable_declaration (variable_declarator name: (identifier) @decl.symbol))
   (ambient_declaration (lexical_declaration (variable_declarator name: (identifier) @decl.symbol)))
   (ambient_declaration (variable_declaration (variable_declarator name: (identifier) @decl.symbol)))
 ])
(program [
   (function_declaration name: (identifier) @decl.symbol)
   (generator_function_declaration name: (identifier) @decl.symbol)
 ])
((program [
   (lexical_declaration (variable_declarator name: (identifier) @decl.symbol value: (_) @_v))
   (variable_declaration (variable_declarator name: (identifier) @decl.symbol value: (_) @_v))
 ]) (#not-match? @_v "^require\\b"))
((assignment_expression left: (member_expression object: (identifier) @_e property: (property_identifier) @decl.symbol))
 (#eq? @_e "exports"))
((assignment_expression left: (member_expression object: (member_expression object: (identifier) @_m
   property: (property_identifier) @_e) property: (property_identifier) @decl.symbol))
 (#eq? @_m "module") (#eq? @_e "exports"))
; types: classes, interfaces, type aliases and enums, at any depth
(class_declaration name: (type_identifier) @decl.type)
(abstract_class_declaration name: (type_identifier) @decl.type)
(interface_declaration name: (type_identifier) @decl.type)
(type_alias_declaration name: (type_identifier) @decl.type)
(enum_declaration name: (identifier) @decl.type)

; class-like bodies: a member's parent
(class_declaration name: (type_identifier) @scope.name) @scope
(abstract_class_declaration name: (type_identifier) @scope.name) @scope
(interface_declaration name: (type_identifier) @scope.name) @scope
(enum_declaration name: (identifier) @scope.name) @scope
(type_alias_declaration name: (type_identifier) @scope.name value: (object_type)) @scope
(variable_declarator name: (identifier) @scope.name value: (class)) @scope
(internal_module name: (identifier) @scope.name) @scope
(internal_module name: (nested_identifier property: (property_identifier) @scope.name)) @scope

; test cases: it / test / specify ('name', ...), with .only .skip .todo .concurrent .failing and .each(...) /
; .each`table`; t.test('name') (tap); never a regex's /x/.test('text')
((call_expression function: (identifier) @_f arguments: (arguments . [(string) (template_string)] @test.name)) @test
 (#any-of? @_f "it" "test" "specify"))
((call_expression function: (member_expression object: [(identifier) (member_expression) (this)]
   property: (property_identifier) @_f) arguments: (arguments . [(string) (template_string)] @test.name)) @test
 (#any-of? @_f "it" "test" "specify"))
((call_expression function: (member_expression object: (identifier) @_f property: (property_identifier) @_m)
   arguments: (arguments . [(string) (template_string)] @test.name)) @test
 (#any-of? @_f "it" "test" "specify") (#any-of? @_m "only" "skip" "todo" "concurrent" "failing"))
((call_expression function: (call_expression function: (member_expression object: (identifier) @_f
   property: (property_identifier) @_e)) arguments: (arguments . [(string) (template_string)] @test.name)) @test
 (#any-of? @_f "it" "test" "specify") (#eq? @_e "each"))
((call_expression function: (call_expression function: (member_expression object: (member_expression
   object: (identifier) @_f property: (property_identifier) @_m) property: (property_identifier) @_e))
   arguments: (arguments . [(string) (template_string)] @test.name)) @test
 (#any-of? @_f "it" "test" "specify") (#any-of? @_m "only" "skip" "todo" "concurrent" "failing") (#eq? @_e "each"))

; items (the target side), as the kit's TypeScript tool reads them (profiles/targets/ts/symbols/symbols.mjs): the
; statements of a file, a namespace and a `declare module` (never a function's body), and the members of classes,
; interfaces, object type aliases, enums and of an object a variable holds
([(program (function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)
  (export_statement declaration: (function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)
  (internal_module body: (statement_block (function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn))])
([(program (generator_function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)
  (export_statement declaration: (generator_function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)])
(function_signature name: (identifier) @name) @item.fn
(class_declaration name: (type_identifier) @name) @item.type
(abstract_class_declaration name: (type_identifier) @name) @item.type
(interface_declaration name: (type_identifier) @name) @item.type
(type_alias_declaration name: (type_identifier) @name) @item.type
(enum_declaration name: (identifier) @name) @item.type
(internal_module name: (identifier) @name) @item.module
(internal_module name: (nested_identifier object: (identifier) @name)) @item.module
(internal_module name: (nested_identifier property: (property_identifier) @name)) @item.module

; members
(class_body (method_definition name: (property_identifier) @name body: (statement_block) @body) @item.fn)
(class_body (method_signature name: (property_identifier) @name) @item.fn)
(class_body (abstract_method_signature name: (property_identifier) @name) @item.fn)
((class_body (public_field_definition name: (property_identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
 (#match? @_v "^(async\\s*)?(function\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
((class_body (public_field_definition name: (property_identifier) @name value: (_) @_v) @item.field)
 (#not-match? @_v "^(async\\s*)?(function\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
(class_body (public_field_definition name: (property_identifier) @name !value) @item.field)
((method_definition name: (property_identifier) @_c parameters: (formal_parameters [
   (required_parameter (accessibility_modifier) pattern: (identifier) @name)
   (optional_parameter (accessibility_modifier) pattern: (identifier) @name)
 ] @item.field)) (#eq? @_c "constructor"))
(interface_body (method_signature name: (property_identifier) @name) @item.fn)
(interface_body (property_signature name: (property_identifier) @name) @item.field)
(type_alias_declaration value: (object_type (method_signature name: (property_identifier) @name) @item.fn))
(type_alias_declaration value: (object_type (property_signature name: (property_identifier) @name) @item.field))
(enum_body name: (property_identifier) @name @item.variant)
(enum_body (enum_assignment name: (property_identifier) @name) @item.variant)

; variables: a function value is a fn, a class value a type, else const (const) or var (let, var)
([(program [(lexical_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
            (variable_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)])
  (export_statement declaration: [(lexical_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
            (variable_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)])
  (internal_module body: (statement_block [(lexical_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
            (variable_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)]))]
 (#match? @_v "^(async\\s*)?(function\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
([(program [(lexical_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)
            (variable_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)])
  (export_statement declaration: [(lexical_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)
            (variable_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)])])
([(program (lexical_declaration kind: "const" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.const))
  (export_statement declaration: (lexical_declaration kind: "const" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.const))
  (internal_module body: (statement_block (lexical_declaration kind: "const" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.const)))
  (ambient_declaration (lexical_declaration kind: "const" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.const))]
 (#not-match? @_v "^(async\\s*)?(function\\b|class\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
([(program (lexical_declaration kind: "let" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (program (variable_declaration (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (export_statement declaration: (lexical_declaration kind: "let" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (export_statement declaration: (variable_declaration (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (internal_module body: (statement_block (lexical_declaration kind: "let" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var)))
  (internal_module body: (statement_block (variable_declaration (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var)))
  (ambient_declaration (lexical_declaration kind: "let" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (ambient_declaration (variable_declaration (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))]
 (#not-match? @_v "^(async\\s*)?(function\\b|class\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
; an object a top-level variable holds: its members, by the variable
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_ body: (_) @body) @_v) @item.fn))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_ body: (_) @body) @_v) @item.fn))))]
 (#match? @_v "^(async\\s*)?(function\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_) @_v) @item.field))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_) @_v) @item.field))))]
 (#not-match? @_v "^(async\\s*)?(function\\b|(<[^>]*>\\s*)?\\([^)]*\\)\\s*(:[^=]*)?=>|[\\w$]+\\s*=>)"))
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (shorthand_property_identifier) @name @item.field))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (shorthand_property_identifier) @name @item.field))))])
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (method_definition name: (property_identifier) @name body: (statement_block) @body) @item.fn))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (method_definition name: (property_identifier) @name body: (statement_block) @body) @item.fn))))])
