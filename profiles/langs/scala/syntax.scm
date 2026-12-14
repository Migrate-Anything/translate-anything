; Scala 2 and 3, read by tree-sitter (tak/core/syntax.py names the capture words).

; imports at the top of the file (one inside a class or a block names members of a local value): the dotted path
; before any `{`, `*` or ` as ` (`import a.b.{C, D}` -> a.b, `import a.b.C as D` -> a.b.C, `import a.b._` -> a.b._).
; The path is several nodes, so the name is read from the statement's text.
((compilation_unit (import_declaration) @import.name @import)
 (#match? @import.name "^import[ \\t]+[\\w$]")
 (#set! name "^import[ \\t]+([\\w$]+(?:\\.[\\w$]+)*)"))

; the file's own names: its package clauses and its top-level objects (an import is relative to the enclosing
; package: `import OptionDef._` names the object OptionDef of the same package)
(package_clause name: (package_identifier) @package)
(compilation_unit (object_definition name: (identifier) @package))

; names other code uses (public by default: a private one, or a protected one with no [scope], is left out):
; defs and vals at the top or in a top-level class, object, trait or extension; every type that is not private
((compilation_unit [
   (function_definition (modifiers)? @_m name: (identifier) @decl.symbol)
   (function_declaration (modifiers)? @_m name: (identifier) @decl.symbol)
   (val_definition (modifiers)? @_m pattern: (identifier) @decl.symbol)
   (var_definition (modifiers)? @_m pattern: (identifier) @decl.symbol)
   (val_declaration (modifiers)? @_m name: (identifier) @decl.symbol)
   (var_declaration (modifiers)? @_m name: (identifier) @decl.symbol)
   (_ body: (template_body [
     (function_definition (modifiers)? @_m name: (identifier) @decl.symbol)
     (function_declaration (modifiers)? @_m name: (identifier) @decl.symbol)
     (val_definition (modifiers)? @_m pattern: (identifier) @decl.symbol)
     (var_definition (modifiers)? @_m pattern: (identifier) @decl.symbol)
     (val_declaration (modifiers)? @_m name: (identifier) @decl.symbol)
     (var_declaration (modifiers)? @_m name: (identifier) @decl.symbol)
   ]))
   (extension_definition body: (function_definition (modifiers)? @_m name: (identifier) @decl.symbol))
   (extension_definition body: (template_body (function_definition (modifiers)? @_m name: (identifier) @decl.symbol)))
 ])
 (#not-match? @_m "\\bprivate\\b|\\bprotected\\b(?!\\[)") (#match? @decl.symbol "^[A-Za-z_]"))
([(class_definition (modifiers)? @_m name: (identifier) @decl.type)
  (trait_definition (modifiers)? @_m name: (identifier) @decl.type)
  (object_definition (modifiers)? @_m name: (identifier) @decl.type)
  (type_definition (modifiers)? @_m name: (type_identifier) @decl.type)]
 (#not-match? @_m "\\b(private|protected)\\b"))
(enum_definition name: (identifier) @decl.type)

(class_definition name: (identifier) @scope.name) @scope
(trait_definition name: (identifier) @scope.name) @scope
(object_definition name: (identifier) @scope.name) @scope
(enum_definition name: (identifier) @scope.name) @scope

; test cases: test("name") / it("name") / property("name") (munit, ScalaTest's FunSuite and FunSpec, ScalaCheck)
((call_expression function: (identifier) @_f arguments: (arguments . (string) @test.name)) @test
 (#any-of? @_f "test" "it" "property")
 (#not-match? @test.name "^\"\"\""))

((function_definition (annotation name: (type_identifier) @_a)) @main (#eq? @_a "main"))
((object_definition body: (template_body (function_definition name: (identifier) @_n) @main)) (#eq? @_n "main"))

; items (the target side): declarations at the top or in a class, object, trait, enum or extension body (a def's
; local defs and vals are not); an enum's cases are variants, a given a var
([(compilation_unit [
    (function_definition name: (identifier) @name body: (_) @body) @item.fn
    (function_declaration name: (identifier) @name) @item.fn
    (val_definition pattern: (identifier) @name) @item.var
    (var_definition pattern: (identifier) @name) @item.var
    (given_definition name: (identifier) @name) @item.var
    (extension_definition body: (function_definition name: (identifier) @name body: (_) @body) @item.fn)
    (extension_definition body: (template_body (function_definition name: (identifier) @name body: (_) @body) @item.fn))
  ])
  (template_body [
    (function_definition name: (identifier) @name body: (_) @body) @item.fn
    (function_declaration name: (identifier) @name) @item.fn
    (val_definition pattern: (identifier) @name) @item.field
    (var_definition pattern: (identifier) @name) @item.field
    (val_declaration name: (identifier) @name) @item.field
    (var_declaration name: (identifier) @name) @item.field
    (given_definition name: (identifier) @name) @item.field
  ])
  (enum_body [
    (function_definition name: (identifier) @name body: (_) @body) @item.fn
    (val_definition pattern: (identifier) @name) @item.field
  ])])
(class_definition name: (identifier) @name) @item.type
(trait_definition name: (identifier) @name) @item.type
(object_definition name: (identifier) @name) @item.type
(enum_definition name: (identifier) @name) @item.type
(type_definition name: (type_identifier) @name) @item.type
(simple_enum_case name: (identifier) @name) @item.variant
(full_enum_case name: (identifier) @name) @item.variant
