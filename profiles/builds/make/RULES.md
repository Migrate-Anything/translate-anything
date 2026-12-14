When you write make rules (a Makefile, or the rules of a Makefile.am), a command that writes several files is one
rule, run once. `a b: deps` with a recipe is two rules with the same recipe: a parallel make (`make -j`) that needs
both runs the command twice, at once, into the same files.

Wrong: the target's build command (`{build_cmd}`) may run twice at once.

```make
{artifact} <other files the command makes>: $(TARGET_SRCS)
	{build_cmd}
```

Right (GNU make 4.3 and later): grouped targets.

```make
{artifact} <other files the command makes> &: $(TARGET_SRCS)
	{build_cmd}
```

Right (any make): a stamp file, and the outputs with an empty recipe.

```make
target.stamp: $(TARGET_SRCS)
	{build_cmd}
	touch $@
{artifact} <other files the command makes>: target.stamp ;
```

In the same way, call the target's build tool from one rule only; every other rule that needs what it makes depends
on that rule's file. Install where the old makefile installed, with its variables (`DESTDIR`, `PREFIX` or
`prefix`, `LIBDIR`...), so a packager's command line still works.
`tak verify deliver` reads make's own database of each makefile (`make -p`, nothing built) and fails a rule that
runs one command once per file.
