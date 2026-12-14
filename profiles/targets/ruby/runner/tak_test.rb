# The kit's test runner for the Ruby target, Ruby and its bundled minitest only: the shape every target's runner gives
# tak (JUnit XML with each test under its file's path, a file that does not load reported as such, `--only
# <file>#<name>`, `--list --files`), with no other gem to install, so a std_only run uses it too.
# Run by the profile's `test` command, in the target root:
#
#   ruby tak_test.rb [--tests test] [--only <ids>] [--files <paths>] [--timeout 600] [--list]
#
# 1. Finds the test files under --tests: `*_test.rb` and `test_*.rb` (--files <paths joined by commas>: only these).
# 2. Runs each file in a child process (a test that calls exit, crashes the interpreter or never ends cannot stop the
#    round), with lib/ and the tests folder on the load path: every `test_*` method of the Minitest::Test classes the
#    file defines, named `Class > test_x`, each on a new instance with setup/teardown (minitest's own run). A failed
#    assertion fails a test (a failure), any other exception too (an error); a test running longer than --timeout
#    seconds fails alone (the child is stopped and started again for the tests after it). A file that does not load
#    is reported as a file that did not load; the other files still run.
# 3. Prints JUnit XML on stdout (one <testsuites>, a suite per test file named by its path) and a line per failure on
#    stderr; exits 0 when every test passed.
#
# --only takes `<file>#<name>` ids joined by commas (to run those tests only). --list: the tests it
# would run, found as for a run, none run: the same XML, every test passing. The kit's tool: never part of the
# translation or its delivery.

require "json"
require "open3"
require "timeout"

def opts
  o = { "tests" => "test", "only" => "", "files" => "", "timeout" => "600", "one" => "", "names" => "", "skip" => "" }
  args = ARGV.dup
  until args.empty?
    a = args.shift
    if a == "--list"
      o["list"] = true
    elsif a.start_with?("--")
      o[a[2..]] = args.shift.to_s
    end
  end
  o
end

def xml_escape(s)
  s.to_s.encode("UTF-8", invalid: :replace, undef: :replace).gsub("&", "&amp;").gsub("<", "&lt;").gsub(">", "&gt;")
   .gsub('"', "&quot;").gsub(/[^\t\n\r -퟿-�]/, "?")
end

# ---- the child: one test file ----------------------------------------------------------------------------------
def child(o)
  out = IO.new(IO.sysopen("/dev/stdout", "w"))
  out.sync = true
  say = ->(h) { out.puts(JSON.generate(h)) }
  root = Dir.pwd
  file = File.expand_path(o["one"], root)
  [File.join(root, o["tests"]), File.join(root, "lib")].each { |d| $LOAD_PATH.unshift(d) if File.directory?(d) }
  begin
    require "minitest"
    Minitest.class_variable_set(:@@installed_at_exit, true)    # a `require "minitest/autorun"` runs nothing more
    load file
  rescue Exception => e # rubocop:disable Lint/RescueException - a file that does not load is reported
    say.call(ev: "broken", detail: "#{e.class}: #{e.message}\n#{(e.backtrace || []).first(20).join("\n")}")
    exit!(0)
  end
  names = o["names"].empty? ? nil : JSON.parse(o["names"])
  skip = o["skip"].empty? ? [] : JSON.parse(o["skip"])
  cases = []
  Minitest::Runnable.runnables.each do |k|
    next unless k < Minitest::Test

    k.public_instance_methods(true).map(&:to_s).grep(/\Atest_/).each do |m|
      loc = k.instance_method(m).source_location
      next unless loc && File.expand_path(loc[0]) == file

      cases << [loc[1], "#{k.name} > #{m}", k, m]
    end
  end
  cases.sort_by!(&:first)
  cases.select! { |_, n, _, _| (names.nil? || names.include?(n)) && !skip.include?(n) }
  if o["list"]
    say.call(ev: "cases", names: cases.map { |c| c[1] })
    exit!(0)
  end
  t = o["timeout"].to_i
  cases.each do |_, name, k, m|
    say.call(ev: "start", name: name)
    t0 = Process.clock_gettime(Process::CLOCK_MONOTONIC)
    res = { status: "pass", message: "", detail: "" }
    so, se = $stdout, $stderr
    buf = StringIO.new
    begin
      $stdout = $stderr = buf
      r = Timeout.timeout(t) { k.new(m).run }
      f = r.failures.first
      if r.skipped?
        res = { status: "skipped", message: f.message.to_s, detail: "" }
      elsif f
        err = f.is_a?(Minitest::UnexpectedError) ? f.error : f
        res = { status: f.is_a?(Minitest::UnexpectedError) ? "error" : "failure",
                message: "#{err.class}: #{err.message}"[0, 2000],
                detail: (err.backtrace || []).reject { |l| l.include?("/minitest/") || l.include?("tak_test.rb") }
                          .first(20).join("\n") }
      end
    rescue Timeout::Error
      res = { status: "error", message: "the test ran longer than #{t} s (stopped)", detail: "" }
    rescue SystemExit => e
      res = { status: "error", message: "the test called exit(#{e.status}): a test fails by raising, it never ends " \
                                        "the process", detail: "" }
    rescue Exception => e # rubocop:disable Lint/RescueException
      res = { status: "error", message: "#{e.class}: #{e.message}"[0, 2000], detail: (e.backtrace || []).first(20).join("\n") }
    ensure
      $stdout, $stderr = so, se
    end
    say.call(ev: "end", name: name, seconds: (Process.clock_gettime(Process::CLOCK_MONOTONIC) - t0).round(3),
             out: buf.string[-3000..] || buf.string, **res)
  end
  exit!(0)
end

# ---- the parent: every file, the report ------------------------------------------------------------------------
def parent(o)
  root = Dir.pwd
  only = o["only"].split(",").map(&:strip).reject(&:empty?)
  want = o["files"].split(",").map(&:strip).reject(&:empty?)
  files = Dir.glob(File.join(o["tests"], "**", "*.rb")).select { |f| f.end_with?("_test.rb") || File.basename(f).start_with?("test_") }
  files = files.map { |f| f.delete_prefix("./") }.sort
  files.select! { |f| want.include?(f) } unless want.empty?
  t = o["timeout"].to_i
  results = {}
  broken = {}
  files.each do |rel|
    names = only.empty? ? nil : only.select { |i| i.split("#", 2)[0] == rel }.map { |i| i.split("#", 2)[1] }
    next if names && names.empty?

    done = []
    skip = []
    loop do
      cmd = [RbConfig.ruby, __FILE__, "--one", rel, "--tests", o["tests"], "--timeout", t.to_s]
      cmd += ["--names", JSON.generate(names)] if names
      cmd += ["--skip", JSON.generate(skip)] unless skip.empty?
      cmd << "--list" if o["list"]
      started = nil
      outs = +""
      errs = +""
      status = nil
      Open3.popen3(*cmd) do |i, so, se, th|
        i.close
        err_reader = Thread.new { se.read }
        begin
          Timeout.timeout(o["list"] ? nil : t * 4 + 60) { outs = so.read }
        rescue Timeout::Error
          Process.kill("KILL", th.pid) rescue nil
          outs = (so.read_nonblock(1 << 20) rescue "")
        end
        status = th.value
        errs = err_reader.value.to_s
      end
      outs.each_line do |line|
        ev = JSON.parse(line) rescue next
        case ev["ev"]
        when "broken" then broken[rel] = ev["detail"]
        when "cases" then done += ev["names"].map { |n| { "name" => n, "status" => "pass", "seconds" => 0 } }
        when "start" then started = ev["name"]
        when "end"
          started = nil
          done << ev
          skip << ev["name"]
        end
      end
      if started.nil? || o["list"]
        broken[rel] = (errs.empty? ? outs : errs)[-6000..] || errs if !status&.success? && done.empty? && !broken.key?(rel)
        break
      end
      done << { "name" => started, "status" => "error", "seconds" => t,
                "message" => "the test did not end (stopped after #{t} s) or ended the process", "detail" => errs[-3000..] || errs }
      skip << started
    end
    results[rel] = done unless done.empty?
  end
  x = ["<?xml version=\"1.0\" encoding=\"UTF-8\"?>", "<testsuites>"]
  broken.each do |rel, why|
    x << "  <testcase name=\"#{xml_escape(rel)}\" file=\"#{xml_escape(rel)}\"><failure message=\"the test file did not " \
         "load\">#{xml_escape(why)}</failure></testcase>"
  end
  failed = 0
  results.each do |rel, cases|
    x << "  <testsuite name=\"#{xml_escape(rel)}\" tests=\"#{cases.size}\">"
    cases.each do |c|
      st = c["status"]
      body = +""
      if %w[failure error].include?(st)
        failed += 1
        body << "<#{st} message=\"#{xml_escape(c['message'].to_s[0, 2000])}\">#{xml_escape(c['detail'].to_s)}</#{st}>"
        warn "FAIL #{rel} #{c['name']}: #{c['message']}"
      elsif st == "skipped"
        body << "<skipped message=\"#{xml_escape(c['message'].to_s[0, 500])}\"/>"
      end
      body << "<system-out>#{xml_escape(c['out'])}</system-out>" unless c["out"].to_s.empty?
      x << "    <testcase name=\"#{xml_escape(c['name'])}\" classname=\"#{xml_escape(rel)}\" file=\"#{xml_escape(rel)}\" " \
           "time=\"#{c['seconds'] || 0}\">#{body}</testcase>"
    end
    x << "  </testsuite>"
  end
  x << "</testsuites>"
  puts x.join("\n")
  warn "#{results.values.sum(&:size)} tests, #{failed} failed, #{broken.size} files did not load"
  broken.each { |rel, why| warn "DID NOT LOAD #{rel}\n#{why}" }
  exit(o["list"] || (failed.zero? && broken.empty?) ? 0 : 1)
end

o = opts
o["one"].empty? ? parent(o) : child(o)
