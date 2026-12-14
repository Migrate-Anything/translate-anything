#include "types.h"
node root_node;
color pick(struct flags *f) { return f->type ? RED : BLUE; }
