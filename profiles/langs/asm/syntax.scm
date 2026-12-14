; Assembly (gas syntax), read by tree-sitter (tak/core/syntax.py names the capture words). The C preprocessor reads a
; .S file first; this grammar reads its lines (#include, #define, #if) as `#` comments, so an include is a comment
; that starts with #include, and its name is cut out of the comment's text.
((line_comment) @import.name @import (#match? @import.name "^#[ \t]*include[ \t]*\"")
 (#set! form "q") (#set! name "^#[ \\t]*include[ \\t]*\"([^\"]+)\""))
((line_comment) @import.name @import (#match? @import.name "^#[ \t]*include[ \t]*<")
 (#set! form "a") (#set! name "^#[ \\t]*include[ \\t]*<([^>]+)>"))
