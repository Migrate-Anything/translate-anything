typedef struct node { int kind; double value; struct node *next; union { long i; char c; } u; char tail[]; } node;
typedef enum color { RED = 1, BLUE = 4 } color;
struct flags { unsigned a : 3; int type; };
extern node root_node;
