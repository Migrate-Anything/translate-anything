<?php
// The kit's test runner for the PHP target, PHP alone: the shape every target's runner gives tak (JUnit XML with each
// test under its file's path, a file that does not load reported as such, `--only <file>#<name>`, `--list --files`),
// with no package to install, so a std_only run uses it too (PHPUnit is a Composer package).
// Run by the profile's `test` command, in the target root:
//
//   php tak_test.php [--tests tests] [--only <ids>] [--files <paths>] [--timeout 600] [--list]
//
// 1. Finds the test files under --tests: `*Test.php` (--files <paths joined by commas>: only these).
// 2. Runs each file in a child process (a test that calls exit, crashes PHP or never ends cannot stop the round), with
//    assertions on (zend.assertions=1, assert.exception=1), the repo's vendor/autoload.php when it has one, else an
//    autoloader that finds a class `A\B\Name` in a file `Name.php` under src/: every class of the file whose name
//    ends in `Test`, each `public function test*()` on a new instance, between `setUp()` and `tearDown()` when the
//    class has them; a test is named `Class > testX`. An AssertionError fails a test (a failure), any other Throwable
//    too (an error); a test running longer than --timeout seconds fails alone (the child is stopped and started again
//    for the tests after it). A file that does not load is reported as a file that did not load.
// 3. Prints JUnit XML on stdout (a suite per test file named by its path) and a line per failure on stderr; exits 0
//    when every test passed.
//
// --only takes `<file>#<name>` ids joined by commas (to run those tests only). --list: the tests it
// would run, none run. The kit's tool: never part of the translation or its delivery.

declare(strict_types=1);

function tak_opts(array $argv): array
{
    $o = ['tests' => 'tests', 'only' => '', 'files' => '', 'timeout' => '600', 'one' => '', 'names' => '', 'skip' => '',
          'list' => false];
    for ($i = 1; $i < count($argv); $i++) {
        $a = $argv[$i];
        if ($a === '--list') {
            $o['list'] = true;
        } elseif (str_starts_with($a, '--') && $i + 1 < count($argv)) {
            $o[substr($a, 2)] = $argv[++$i];
        }
    }
    return $o;
}

function tak_x(string $s): string
{
    $s = mb_convert_encoding($s, 'UTF-8', 'UTF-8');
    $s = preg_replace('/[^\x09\x0A\x0D\x20-\x{D7FF}\x{E000}-\x{FFFD}]/u', '?', $s) ?? '';
    return htmlspecialchars($s, ENT_QUOTES | ENT_XML1, 'UTF-8');
}

// ---- the child: one test file ------------------------------------------------------------------------------------
function tak_child(array $o): void
{
    $out = fopen('php://stdout', 'w');
    $say = function (array $ev) use ($out): void {
        fwrite($out, json_encode($ev, JSON_INVALID_UTF8_SUBSTITUTE) . "\n");
        fflush($out);
    };
    $root = getcwd();
    if (is_file("$root/vendor/autoload.php")) {
        require_once "$root/vendor/autoload.php";
    }
    spl_autoload_register(function (string $class) use ($root): void {
        $short = substr($class, (int) strrpos('\\' . $class, '\\'));
        foreach (['src', 'lib', '.'] as $d) {
            if (!is_dir("$root/$d")) {
                continue;
            }
            $it = new RecursiveIteratorIterator(new RecursiveDirectoryIterator("$root/$d", FilesystemIterator::SKIP_DOTS));
            foreach ($it as $f) {
                if ($f->getFilename() === "$short.php" && !str_contains($f->getPathname(), '/vendor/')) {
                    require_once $f->getPathname();
                    return;
                }
            }
        }
    });
    $file = $root . '/' . $o['one'];
    $before = get_declared_classes();
    ob_start();
    try {
        require $file;
    } catch (Throwable $e) {
        ob_end_clean();
        $say(['ev' => 'broken', 'detail' => get_class($e) . ': ' . $e->getMessage() . ' in ' . $e->getFile() . ':' . $e->getLine()]);
        return;
    }
    ob_end_clean();
    $names = $o['names'] === '' ? null : json_decode($o['names'], true);
    $skip = $o['skip'] === '' ? [] : json_decode($o['skip'], true);
    $cases = [];
    foreach (array_diff(get_declared_classes(), $before) as $cls) {
        $rc = new ReflectionClass($cls);
        if (!str_ends_with($rc->getShortName(), 'Test') || $rc->isAbstract() || realpath((string) $rc->getFileName()) !== realpath($file)) {
            continue;
        }
        foreach ($rc->getMethods(ReflectionMethod::IS_PUBLIC) as $m) {
            if (str_starts_with($m->getName(), 'test') && !$m->isStatic() && $m->getNumberOfRequiredParameters() === 0) {
                $n = $rc->getShortName() . ' > ' . $m->getName();
                if (($names === null || in_array($n, $names, true)) && !in_array($n, $skip, true)) {
                    $cases[] = [$m->getStartLine(), $n, $cls, $m->getName()];
                }
            }
        }
    }
    usort($cases, fn ($a, $b) => $a[0] <=> $b[0]);
    if ($o['list']) {
        $say(['ev' => 'cases', 'names' => array_column($cases, 1)]);
        return;
    }
    foreach ($cases as [$line, $n, $cls, $meth]) {
        $say(['ev' => 'start', 'name' => $n]);
        $t0 = microtime(true);
        $res = ['status' => 'pass', 'message' => '', 'detail' => ''];
        ob_start();
        try {
            $obj = new $cls();
            if (method_exists($obj, 'setUp')) {
                $obj->setUp();
            }
            try {
                $obj->$meth();
            } finally {
                if (method_exists($obj, 'tearDown')) {
                    $obj->tearDown();
                }
            }
        } catch (AssertionError $e) {
            $res = ['status' => 'failure', 'message' => 'AssertionError: ' . $e->getMessage(), 'detail' => $e->getTraceAsString()];
        } catch (Throwable $e) {
            $res = ['status' => 'error', 'message' => get_class($e) . ': ' . $e->getMessage(), 'detail' => $e->getTraceAsString()];
        }
        $printed = (string) ob_get_clean();
        $say(['ev' => 'end', 'name' => $n, 'seconds' => round(microtime(true) - $t0, 3), 'out' => substr($printed, -3000)] + $res);
    }
}

// ---- the parent: every file, the report --------------------------------------------------------------------------
function tak_parent(array $o): int
{
    $root = getcwd();
    $only = array_values(array_filter(array_map('trim', explode(',', $o['only']))));
    $want = array_values(array_filter(array_map('trim', explode(',', $o['files']))));
    $files = [];
    if (is_dir("$root/{$o['tests']}")) {
        $it = new RecursiveIteratorIterator(new RecursiveDirectoryIterator("$root/{$o['tests']}", FilesystemIterator::SKIP_DOTS));
        foreach ($it as $f) {
            if (str_ends_with($f->getFilename(), 'Test.php')) {
                $files[] = substr($f->getPathname(), strlen($root) + 1);
            }
        }
    }
    sort($files);
    if ($want) {
        $files = array_values(array_intersect($files, $want));
    }
    $t = (int) $o['timeout'];
    $results = [];
    $broken = [];
    foreach ($files as $rel) {
        $names = null;
        if ($only) {
            $names = [];
            foreach ($only as $id) {
                [$f, $n] = array_pad(explode('#', $id, 2), 2, '');
                if ($f === $rel) {
                    $names[] = $n;
                }
            }
            if (!$names) {
                continue;
            }
        }
        $done = [];
        $skip = [];
        while (true) {
            $cmd = [PHP_BINARY, '-d', 'zend.assertions=1', '-d', 'assert.exception=1', '-d', 'display_errors=stderr',
                    __FILE__, '--one', $rel, '--timeout', (string) $t];
            if ($names !== null) {
                array_push($cmd, '--names', json_encode($names));
            }
            if ($skip) {
                array_push($cmd, '--skip', json_encode($skip));
            }
            if ($o['list']) {
                $cmd[] = '--list';
            }
            $p = proc_open($cmd, [1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes);
            stream_set_blocking($pipes[1], false);
            stream_set_blocking($pipes[2], false);
            $outs = '';
            $errs = '';
            $started = null;
            $last = microtime(true);
            while (true) {
                $chunk = (string) fread($pipes[1], 65536);
                $errs .= (string) fread($pipes[2], 65536);
                if ($chunk !== '') {
                    $outs .= $chunk;
                    if (str_contains($chunk, '"ev":"start"') || str_contains($chunk, '"ev":"end"')) {
                        $last = microtime(true);
                    }
                }
                $st = proc_get_status($p);
                if (!$st['running']) {
                    $outs .= (string) stream_get_contents($pipes[1]);
                    $errs .= (string) stream_get_contents($pipes[2]);
                    break;
                }
                if (!$o['list'] && microtime(true) - $last > $t) {
                    proc_terminate($p, 9);
                    break;
                }
                usleep(20000);
            }
            proc_close($p);
            foreach (explode("\n", $outs) as $line) {
                $ev = json_decode($line, true);
                if (!is_array($ev)) {
                    continue;
                }
                if ($ev['ev'] === 'broken') {
                    $broken[$rel] = $ev['detail'];
                } elseif ($ev['ev'] === 'cases') {
                    foreach ($ev['names'] as $n) {
                        $done[] = ['name' => $n, 'status' => 'pass', 'seconds' => 0];
                    }
                } elseif ($ev['ev'] === 'start') {
                    $started = $ev['name'];
                } elseif ($ev['ev'] === 'end') {
                    $started = null;
                    $done[] = $ev;
                    $skip[] = $ev['name'];
                }
            }
            if ($started === null || $o['list']) {
                if (!$done && !isset($broken[$rel]) && trim($errs) !== '') {
                    $broken[$rel] = substr($errs, -6000);
                }
                break;
            }
            $done[] = ['name' => $started, 'status' => 'error', 'seconds' => $t, 'detail' => substr($errs, -3000),
                       'message' => "the test did not end (stopped after $t s) or ended the process"];
            $skip[] = $started;
        }
        if ($done) {
            $results[$rel] = $done;
        }
    }
    $x = ['<?xml version="1.0" encoding="UTF-8"?>', '<testsuites>'];
    foreach ($broken as $rel => $why) {
        $x[] = '  <testcase name="' . tak_x($rel) . '" file="' . tak_x($rel) . '"><failure message="the test file did not load">'
             . tak_x($why) . '</failure></testcase>';
    }
    $failed = 0;
    foreach ($results as $rel => $cases) {
        $x[] = '  <testsuite name="' . tak_x($rel) . '" tests="' . count($cases) . '">';
        foreach ($cases as $c) {
            $body = '';
            if ($c['status'] === 'failure' || $c['status'] === 'error') {
                $failed++;
                $body = '<' . $c['status'] . ' message="' . tak_x(substr((string) $c['message'], 0, 2000)) . '">'
                      . tak_x((string) ($c['detail'] ?? '')) . '</' . $c['status'] . '>';
                fwrite(STDERR, "FAIL $rel {$c['name']}: {$c['message']}\n");
            }
            if (($c['out'] ?? '') !== '') {
                $body .= '<system-out>' . tak_x($c['out']) . '</system-out>';
            }
            $x[] = '    <testcase name="' . tak_x($c['name']) . '" classname="' . tak_x($rel) . '" file="' . tak_x($rel)
                 . '" time="' . ($c['seconds'] ?? 0) . '">' . $body . '</testcase>';
        }
        $x[] = '  </testsuite>';
    }
    $x[] = '</testsuites>';
    echo implode("\n", $x), "\n";
    $total = array_sum(array_map('count', $results));
    fwrite(STDERR, "$total tests, $failed failed, " . count($broken) . " files did not load\n");
    foreach ($broken as $rel => $why) {
        fwrite(STDERR, "DID NOT LOAD $rel\n$why\n");
    }
    return ($o['list'] || ($failed === 0 && !$broken)) ? 0 : 1;
}

$o = tak_opts($argv);
if ($o['one'] !== '') {
    tak_child($o);
    exit(0);
}
exit(tak_parent($o));
