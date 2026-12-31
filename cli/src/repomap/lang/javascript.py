"""The JavaScript/TypeScript adapter: what is the same whichever test runner a project uses. The source files, the
bundled recorder and TypeScript reader, and how a recording's tests are named are shared; running the tests under
the recorder is up to the project's runner (lang/vitest.py, jest.py, mocha.py, node_test.py), which the recording names.
"""
import hashlib, json, os, re, shutil, subprocess
from pathlib import Path

NAME = "javascript"
LABEL = "TypeScript or JavaScript"  # how messages name the language

# the bundle and the Vitest setup files shipped inside the pip package
JS = Path(__file__).resolve().parents[1] / "_plugin" / "js"
BUNDLE = JS / "repomap-js.mjs"
READER = JS / "repomap-reader.mjs"  # the TypeScript source reader, a bundle of its own (it carries TypeScript)

# the project's own source, as opposed to type declarations, tests and installed packages
SOURCE_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TEST_NAME_PARTS = (".test.", ".spec.")
NOT_SOURCE_FOLDERS = {"node_modules", "dist", "build", "coverage", "__tests__", ".repomap"}

# the test runners repomap can record with, in the order 'record' tries them; a recording that names none is Vitest's
RUNNERS = {}
DEFAULT_RUNNER = "vitest"

# what the reader found in each source text, by (file extension, hash of the text): reading costs a Node process, and
# impact and refresh ask about the same recorded file many times
READ_CACHE = {}


def runner_named(name):
    """The runner module for a runner name; stops if repomap doesn't know it."""
    if name not in RUNNERS:
        raise SystemExit(f"repomap can't record with '{name}' yet. It can record with: {', '.join(RUNNERS)}.")
    return RUNNERS[name]


def runner_for(memory):
    """The runner a recording was made with: the one it names, or Vitest for recordings made before runners were
    told apart."""
    return runner_named(memory.get("runner", DEFAULT_RUNNER))


def detect_runner(folder=Path(".")):
    """The name of the runner a project uses, from its package.json, or None if it uses none repomap knows."""
    return next((name for name, runner in RUNNERS.items() if runner.is_used(folder)), None)


def is_project(folder=Path(".")):
    """Whether a folder is a JavaScript/TypeScript project whose tests repomap can record."""
    return detect_runner(folder) is not None


def recorder_env(memory, out, extra_env=None):
    """The environment the JS recorder reads in the test processes, the same for every runner: where the package
    and project are, where to write, and how much to record."""
    options = memory.get("trace_opts", {})
    return {**os.environ,
            "REPOMAP_ROOT": str(Path(memory["package"]).resolve()), "REPOMAP_PROJECT": str(Path(".").resolve()),
            "REPOMAP_OUT": str(Path(out).resolve()),
            "REPOMAP_PIECES": str((Path(out).parent / "pieces").resolve()),
            "REPOMAP_STEPS": str(options.get("steps", 500)),
            "REPOMAP_VALUES": "1" if options.get("values", True) else "0",
            "REPOMAP_REPR": str(options.get("repr_len", 300)),
            **(extra_env or {})}


def traced_test_command(memory, test_args, out, plugin=None, extra_env=None):
    """The command and environment that run 'test_args' under the recorder, with the recording's runner."""
    # 'repomap call --from' needs no plugin here: the recorder replays the call when REPOMAP_REPLAY is set
    if plugin and plugin != "repomap_replay":
        raise SystemExit(f"'{plugin}' isn't available for JavaScript projects yet.")
    return runner_for(memory).traced_test_command(memory, test_args, out, extra_env)


def could_not_run(exit_code, output, memory=None):
    """When the runner could not run the tests at all, the lines of its output that say why; None when they ran."""
    return runner_for(memory or {}).could_not_run(exit_code, output)


def run_command(memory, tests):
    """The command a person runs to run these tests themselves, in the recording's runner. When the tests are
    every recorded test of their files, the command names only the files, with no name pattern."""
    return runner_for(memory).run_command(memory, tests, whole_files=covers_whole_files(memory, tests))


def covers_whole_files(memory, tests):
    """Whether these tests are all the recorded tests of the files they're in."""
    recorded = memory.get("tests_map") or {}
    files = {test.split("::", 1)[0] for test in tests}
    in_those_files = {test for test in recorded if test.split("::", 1)[0] in files}
    return bool(in_those_files) and in_those_files <= set(tests)


def is_source(path):
    """Whether a file is project source: a JS/TS file that isn't a type declaration or a test."""
    name = path.name
    return (name.endswith(SOURCE_SUFFIXES) and not name.endswith(".d.ts")
            and not any(part in name for part in TEST_NAME_PARTS)
            and not NOT_SOURCE_FOLDERS.intersection(path.parts))


def source_files(package):
    """Every file of the package's own code, sorted, as paths relative to where repomap runs."""
    return sorted(str(path) for path in Path(package).rglob("*") if path.is_file() and is_source(path))


def parse_error(path):
    """Why the file at 'path' isn't valid TypeScript/JavaScript, as (line number, message), or None when it parses."""
    error = read_sources({str(path): Path(path).read_text(errors="replace")})[str(path)]["error"]
    return tuple(error) if error else None


def functions(source, filename):
    """[(start, end, name)] for every function in a source text, outer ones first, named the way the graph keys
    them ('Cart.add', 'receipt.<anonymous:15>'). The file name only says how to parse it (.ts, .tsx, .js...)."""
    found = read_sources({filename: source})[filename]["functions"]
    return sorted((tuple(span) for span in found), key=lambda span: (span[0], -span[1]))


def callables(source, filename):
    """The functions in a source text that 'repomap call' can call on their own, with the call to offer for each
    (_plugin/js/static.mjs, callablesIn). The file name only says how to parse it."""
    return read_sources({filename: source})[filename]["callables"]


def read_sources(texts):
    """{file name: {'functions': [[start, end, name]], 'error': [line, message] or None}} for {file name: text}, read
    by the bundled TypeScript reader in one Node process. Texts read before come from READ_CACHE."""
    def cache_key(name, text):
        return Path(name).suffix, hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()

    # read only the texts not seen before, all in one go
    missing = {name: text for name, text in texts.items() if cache_key(name, text) not in READ_CACHE}
    if missing:
        script = ("let input = ''; for await (const chunk of process.stdin) input += chunk;"
                  f"const {{ readSources }} = await import({json.dumps(READER.as_uri())});"
                  "process.stdout.write(JSON.stringify(readSources(JSON.parse(input))));")
        command = [shutil.which("node") or "node", "--input-type=module", "-e", script]
        found = subprocess.run(command, input=json.dumps(missing), capture_output=True, text=True)
        if found.returncode != 0:
            raise SystemExit(f"Reading the TypeScript source failed:\n{found.stderr[-2000:]}")
        for name, result in json.loads(found.stdout).items():
            READ_CACHE[cache_key(name, missing[name])] = result

    return {name: READ_CACHE[cache_key(name, text)] for name, text in texts.items()}


def guess_package():
    """The one folder under src/ that holds source files, else src/ itself if it holds source, else None."""
    src = Path("src")
    if not src.is_dir():
        return None
    folders = [folder for folder in sorted(src.iterdir()) if folder.is_dir() and source_files(folder)]
    if len(folders) == 1 and not any(is_source(path) for path in src.iterdir() if path.is_file()):
        return str(folders[0])
    return "src" if source_files(src) else None


def guess_interpreter():
    """Node on PATH."""
    return shutil.which("node") or "node"


def extract_static(package, files=None):
    """The source layer of the code graph, read by the bundled TypeScript reader (_plugin/js/static.mjs): the same
    dots and arrows the Python reader gives, for .ts and .js files. 'files' limits it to those file keys."""
    script = ("const [, root, only] = process.argv;"
              f"const {{ extractStatic }} = await import({json.dumps(READER.as_uri())});"
              "process.stdout.write(JSON.stringify(extractStatic(root, only ? JSON.parse(only) : null)));")
    command = [shutil.which("node") or "node", "--input-type=module", "-e", script, "--", str(Path(package).resolve()),
               json.dumps(sorted(files)) if files is not None else ""]
    found = subprocess.run(command, capture_output=True, text=True)
    if found.returncode != 0:
        raise SystemExit(f"Reading the TypeScript source failed:\n{found.stderr[-2000:]}")
    extracted = json.loads(found.stdout)
    extracted["arrows"] = [tuple(arrow) for arrow in extracted["arrows"]]
    return extracted


# 'repomap call' writes its one-test file here, inside the project, so the runner treats it like the project's tests
CALL_FOLDER = Path(".repomap") / "call"
CALL_TEST_NAME = "repomap call"

# The one-test file 'repomap call' runs (decision D12). The expression is evaluated with the module's exports in scope,
# plus what the package's index file exports, the way the Python version sees the module's names and its top package. '@ts-nocheck' keeps a type-checking runner (ts-jest) from
# refusing the file over how it reaches the recorder.
CALL_TEST = """// @ts-nocheck
// Written by 'repomap call'. Calls {shown} in the project's own test runner, which records it like a test.
{test_import}import {{ writeFileSync }} from "node:fs";
import * as calledModule from {module};
{package_import}
const RESULT = {result_path};
const EXPRESSION = {expression};

{test_function}({test_name}, async () => {{
  // the names the expression can use: what the package's index exports, then the module's own exports
  const scope = {{ ...packageIndex, ...calledModule }};
  const names = Object.keys(scope).filter(name => /^[A-Za-z_$][\\w$]*$/.test(name) && name !== "default");

  let evaluate;
  try {{
    evaluate = new Function(...names, `return (${{EXPRESSION}}\\n);`);
  }} catch (error) {{
    writeFileSync(RESULT, JSON.stringify({{ invalid: String(error?.message ?? error) }}));
    return;
  }}

  let result;
  try {{
    let value = evaluate(...names.map(name => scope[name]));
    if (value && typeof value.then === "function") value = await value;
    result = {{ returned: globalThis.__repomap.describe(value) }};
  }} catch (error) {{
    result = {{ raised: `${{error?.name ?? "Error"}}: ${{error?.message ?? error}}`.slice(0, 300) }};
  }}
  writeFileSync(RESULT, JSON.stringify(result));
}});
"""


# 'repomap call "src/ui/Row.tsx:<Row item={...} />"' renders a component with the props given (the React section of
# docs/typescript-design.md: "run with values" becomes "render with props"). JSX can't be built at run time, so the
# expression is written into a .tsx test file for the runner to compile, with each name it uses taken from the module
# (or the package index), else from the global scope. The result is the HTML it rendered; the recording has the renders.
RENDER_TEST = """// @ts-nocheck
// Written by 'repomap call'. Renders {shown} in the project's own test runner, which records it like a test.
{test_import}import {{ writeFileSync }} from "node:fs";
import {{ render }} from "@testing-library/react";
import * as calledModule from {module};
{package_import}
const RESULT = {result_path};
const scope = {{ ...packageIndex, ...calledModule }};
const pick = name => Object.prototype.hasOwnProperty.call(scope, name) ? scope[name] : globalThis[name];

{test_function}({test_name}, async () => {{
  // the names the JSX uses
{bindings}
  let result;
  try {{
    const rendered = render(
      {expression}
    );
    const html = rendered.container.innerHTML;
    result = {{ returned: {{ type: "HTML", repr: html.length > 300 ? html.slice(0, 299) + "…" : html }} }};
    rendered.unmount();
  }} catch (error) {{
    result = {{ raised: `${{error?.name ?? "Error"}}: ${{error?.message ?? error}}`.slice(0, 300) }};
  }}
  writeFileSync(RESULT, JSON.stringify(result));
}});
"""

# words that can't be bound to a value, so the render file leaves them alone
JS_RESERVED = set("""break case catch class const continue debugger default delete do else export extends false finally
for function if import in instanceof new null return super switch this throw true try typeof var void while with yield
let static await async enum implements interface package private protected public undefined NaN Infinity of as""".split())


def is_jsx(expression):
    """True for '<Row item={item} />': the expression is an element to render, not a call."""
    return expression.lstrip().startswith("<")


def names_in(expression):
    """The words in a JSX expression that could be names of values: everything that looks like an identifier, minus
    reserved words and properties ('item.name' gives 'item', not 'name'). Extra words are harmless: each is only looked
    up, and one the module doesn't have is taken from the global scope or is undefined."""
    found = []
    for match in re.finditer(r"(?<![\w$.])[A-Za-z_$][\w$]*", expression):
        word = match.group()
        if word not in JS_RESERVED and word not in found:
            found.append(word)
    return found


def find_module(spec, package):
    """The source file 'repomap call' means by 'spec': a path from the project folder or from the package folder,
    with or without its extension ('src/shopkit/money.ts', 'src/shopkit/money', 'money'). Stops if there is none."""
    bases = [Path("."), Path(package)] if package else [Path(".")]
    endings = ["", *SOURCE_SUFFIXES, *(f"/index{suffix}" for suffix in SOURCE_SUFFIXES)]
    for base in bases:
        for ending in endings:
            candidate = base / (spec + ending)
            if candidate.is_file() and candidate.name.endswith(SOURCE_SUFFIXES):
                return candidate
    raise SystemExit(f"repomap call: no TypeScript or JavaScript file {spec!r} in this project"
                     + (f" or in {package}" if package else "") + ".")


def parse_call(spec, package):
    """'file:expression' -> (source file, expression), e.g. 'src/shopkit/money.ts:roundCents(1.005)'."""
    module, sep, expression = spec.partition(":")
    module, expression = module.strip(), expression.strip()
    if not sep or not module or not expression:
        raise SystemExit("repomap call needs FILE:EXPRESSION, e.g. \"src/shopkit/money.ts:roundCents(1.005)\"")
    return find_module(module, package), expression


def call_test_file(memory, module_file, expression, result_path):
    """Write the one-test file that calls 'expression' with 'module_file''s exports (and the package index's) in
    scope and saves what it returned or raised to 'result_path'. It goes in .repomap/call/, inside the project, so
    the runner's own settings (TypeScript, path aliases, setup files) apply. Returns its path."""
    runner = runner_for(memory)
    CALL_FOLDER.mkdir(parents=True, exist_ok=True)
    for old in CALL_FOLDER.glob("repomap-call.test.*"):
        old.unlink()

    # a TypeScript module gets a TypeScript test file; a JavaScript one, the kind of file its runner loads as a module;
    # rendering JSX needs a file the runner compiles JSX in
    is_typescript = module_file.suffix in (".ts", ".tsx", ".mts", ".cts")
    suffix = ".ts" if is_typescript else (".js" if runner.NAME == "jest" else ".mjs")
    if is_jsx(expression):
        if not Path("node_modules/@testing-library/react").is_dir():
            raise SystemExit("repomap call: rendering a component needs @testing-library/react in the project "
                             "(npm install -D @testing-library/react)")
        suffix = ".tsx" if is_typescript else ".jsx"
    test_file = CALL_FOLDER / f"repomap-call.test{suffix}"

    # import the module the way a test next to it would: TypeScript imports leave off '.ts'
    target = os.path.relpath(module_file.resolve(), CALL_FOLDER.resolve())
    if not target.startswith("."):
        target = "./" + target
    target = re.sub(r"\.tsx?$", "", target)

    # the package's index file (src/shopkit/index.ts), whose exports are in scope too, as in a test that imports the
    # package; an empty object when there is none
    index = next((Path(memory["package"]) / f"index{ending}" for ending in SOURCE_SUFFIXES
                  if memory.get("package") and (Path(memory["package"]) / f"index{ending}").is_file()), None)
    package_import = "const packageIndex = {};\n"
    if index and index.resolve() != module_file.resolve():
        index_target = os.path.relpath(index.resolve(), CALL_FOLDER.resolve())
        package_import = f"import * as packageIndex from {json.dumps(re.sub(r'[.]tsx?$', '', index_target))};\n"
    elif index:
        package_import = "const packageIndex = calledModule;\n"

    common = dict(shown=expression.replace("\n", " ")[:200], test_import=runner.CALL_IMPORT,
                  test_function=runner.CALL_FUNCTION, test_name=json.dumps(CALL_TEST_NAME), module=json.dumps(target),
                  package_import=package_import, result_path=json.dumps(str(result_path)))
    if is_jsx(expression):
        bindings = "\n".join(f"  const {name} = pick({json.dumps(name)});" for name in names_in(expression))
        test_file.write_text(RENDER_TEST.format(**common, bindings=bindings, expression=expression.strip()))
    else:
        test_file.write_text(CALL_TEST.format(**common, expression=json.dumps(expression)))
    return test_file


# Node flags that take the next word as their value, so the script is the first word after them
NODE_FLAGS_WITH_VALUE = {"--import", "--require", "-r", "--loader", "--experimental-loader", "--conditions", "-C",
                         "--env-file", "--input-type", "--stack-size", "--max-old-space-size"}


def trace_command(argv, memory, out, result_path):
    """The command and environment that run a Node program ('node [flags] script args', 'tsx script args', or either
    after 'npx') with every package file recorded (_plugin/js/trace.mjs), as one run written to 'out'. How the
    program ended goes to 'result_path'. Stops for anything that isn't a Node program."""
    words = list(argv)
    if words[:1] == ["npx"]:
        words = words[1:]
    if not words:
        raise SystemExit("repomap trace needs a command after '--', e.g. repomap trace -- npx tsx scripts/demo.ts")

    # 'tsx script' is Node with tsx's loader
    program = Path(words[0]).name
    if program == "tsx":
        node_flags, rest = ["--import", "tsx"], words[1:]
    elif re.fullmatch(r"node(\.exe)?", program):
        node_flags, rest = [], words[1:]
    else:
        raise SystemExit(f"repomap trace: {words[0]!r} isn't 'node' or 'tsx'. In a TypeScript/JavaScript project, "
                         "trace a Node program: repomap trace -- node script.js, or -- npx tsx script.ts")

    # Node's own flags come first; repomap's file is loaded after them, so it sees what the project's loader compiled
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        node_flags.append(flag)
        if flag in NODE_FLAGS_WITH_VALUE and rest:
            node_flags.append(rest.pop(0))
    if not rest:
        raise SystemExit("repomap trace: no script to run after the Node flags.")

    folder = Path(".repomap") / "trace"
    folder.mkdir(parents=True, exist_ok=True)
    register = folder / "register.mjs"
    register.write_text("// Written by 'repomap trace'. Records the program this Node process runs.\n"
                        f"import {{ recordProgram }} from {json.dumps(BUNDLE.as_uri())};\n"
                        "recordProgram();\n")

    env = {**recorder_env(memory, out), "REPOMAP_RESULT": str(Path(result_path).resolve())}
    command = [memory.get("python") or guess_interpreter(), *node_flags, "--import", str(register.resolve()), *rest]
    return command, env


# the runners register last: each one reads this module's shared parts
from . import jest, mocha, node_test, vitest  # noqa: E402

RUNNERS[vitest.NAME] = vitest
RUNNERS[jest.NAME] = jest
RUNNERS[mocha.NAME] = mocha
RUNNERS[node_test.NAME] = node_test
