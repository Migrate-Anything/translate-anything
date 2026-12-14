; JavaScript, read by tree-sitter (tak/core/syntax.py names the capture words). The grammar javascript reads JSX too;
; a .vue file's <script> (cut by [syntax] regions) is read by tsx, as it may be TypeScript: so these queries name no
; node only one of the two grammars has (a class name or a field is `_`). Flow / TypeScript declarations in a .js file
; are errors to javascript: the ERROR patterns keep their names.

; imports: import ... from 'x', export ... from 'x', import('x'), require('x') and loader.require('x'),
; a string literal only
(import_statement source: (string) @import.name) @import
(export_statement source: (string) @import.name) @import
(call_expression function: (import) arguments: (arguments . (comment)* . (string) @import.name)) @import
((call_expression function: (identifier) @_f arguments: (arguments . (comment)* . (string) @import.name)) @import
 (#eq? @_f "require"))
((call_expression function: (member_expression property: (property_identifier) @_f)
   arguments: (arguments . (comment)* . (string) @import.name)) @import (#eq? @_f "require"))

; names other code uses. symbols: exported functions and variables, top-level functions and variables (a variable
; set to require(...) is an import, not a name), exports.x = ... / module.exports.x = ...
(export_statement declaration: [
   (function_declaration name: (identifier) @decl.symbol)
   (generator_function_declaration name: (identifier) @decl.symbol)
   (lexical_declaration (variable_declarator name: (identifier) @decl.symbol))
   (variable_declaration (variable_declarator name: (identifier) @decl.symbol))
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
; types: classes at any depth; `interface X` / `type X` / `enum X` (Flow, TypeScript), which this grammar reads as an
; error: the two names side by side in it
(class_declaration name: (_) @decl.type)
((ERROR (identifier) @_k . (identifier) @decl.type) (#any-of? @_k "interface" "type" "enum"))
((ERROR (identifier) @_k .) . (expression_statement . (identifier) .) @decl.type
 (#any-of? @_k "interface" "type" "enum"))
((assignment_expression left: (identifier) @_k . (ERROR . (identifier) @decl.type)) (#eq? @_k "type"))

; class-like bodies: a member's parent
(class_declaration name: (_) @scope.name) @scope
(variable_declarator name: (identifier) @scope.name value: (class)) @scope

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
; statements of a file (never a function's body), the members of classes and of an object a variable holds.
; A #private member is left out (its name would keep the #).
([(program (function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)
  (export_statement declaration: (function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)])
([(program (generator_function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)
  (export_statement declaration: (generator_function_declaration name: (identifier) @name body: (statement_block) @body) @item.fn)])
(class_declaration name: (_) @name) @item.type

; members
(class_body (method_definition name: (property_identifier) @name body: (statement_block) @body) @item.fn)
((class_body (_ property: (property_identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
 (#match? @_v "^(async\\s*)?(function\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
((class_body (_ property: (property_identifier) @name value: (_) @_v) @item.field)
 (#not-match? @_v "^(async\\s*)?(function\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
(class_body (_ property: (property_identifier) @name !value) @item.field)

; variables: a function value is a fn, a class value a type, else const (const) or var (let, var)
([(program [(lexical_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
            (variable_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)])
  (export_statement declaration: [(lexical_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)
            (variable_declaration (variable_declarator name: (identifier) @name value: (_ body: (_) @body) @_v) @item.fn)])]
 (#match? @_v "^(async\\s*)?(function\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
([(program [(lexical_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)
            (variable_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)])
  (export_statement declaration: [(lexical_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)
            (variable_declaration (variable_declarator name: (identifier) @name value: (class)) @item.type)])])
([(program (lexical_declaration kind: "const" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.const))
  (export_statement declaration: (lexical_declaration kind: "const" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.const))]
 (#not-match? @_v "^(async\\s*)?(function\\b|class\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
([(program (lexical_declaration kind: "let" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (program (variable_declaration (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (export_statement declaration: (lexical_declaration kind: "let" (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))
  (export_statement declaration: (variable_declaration (variable_declarator name: (identifier) @name value: (_)? @_v) @item.var))]
 (#not-match? @_v "^(async\\s*)?(function\\b|class\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
; an object a top-level variable holds: its members, by the variable
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_ body: (_) @body) @_v) @item.fn))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_ body: (_) @body) @_v) @item.fn))))]
 (#match? @_v "^(async\\s*)?(function\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_) @_v) @item.field))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (pair key: (property_identifier) @name value: (_) @_v) @item.field))))]
 (#not-match? @_v "^(async\\s*)?(function\\b|\\([^)]*\\)\\s*=>|[\\w$]+\\s*=>)"))
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (shorthand_property_identifier) @name @item.field))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (shorthand_property_identifier) @name @item.field))))])
([(program (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (method_definition name: (property_identifier) @name body: (statement_block) @body) @item.fn))))
  (export_statement declaration: (lexical_declaration (variable_declarator name: (identifier) @parent value: (object
     (method_definition name: (property_identifier) @name body: (statement_block) @body) @item.fn))))])
