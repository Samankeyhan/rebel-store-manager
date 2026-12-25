// `npm run check:writes` — fails if a screen can change something without asking whether the user may
// («بازدیدکننده» only looks; the server refuses the call in any case, this keeps dead buttons off the screen).
//
// A file in app/ or components/ that uses a write helper of lib/api.ts (any exported function that sends a method other
// than GET), or links to a screen that lib/nav.ts marks `needs: "write"`, must do one of:
//  1. use the guard: <WriteBtn>, <WriteOnly>, <WriteFields> (components/common/write-only.tsx), useCanWrite or useCan;
//  2. say who opens it: `// writes: opened only from components/x/y.tsx` (several: comma-separated). Each named file must
//     exist, import this one, and itself pass this check;
//  3. say which screen it is: `// writes: screen /sales/new`, a screen that lib/nav.ts marks with `needs`.
// It cannot see whether the guard is on the right button: look at the screen as a «بازدیدکننده» too.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs"
import { basename, join } from "node:path"
import { fileURLToPath } from "node:url"

const root = join(fileURLToPath(import.meta.url), "..", "..")
const read = (rel) => readFileSync(join(root, rel), "utf8").replaceAll("\r\n", "\n")

/** Sent with POST but saving nothing (api/auth.py allows a viewer the same ones), or the user's own account. */
const NOT_WRITES = /^(preview\w+|stockCheck|getEditPreview|suggestLoanPayment|login|logout|changePassword|updateMyMobile)$/
const GUARD = /<Write(Btn|Only|Fields)\b|\buse(CanWrite|Can)\(/
const OPENED = /\/\/ writes: opened only from ([^\n]+)/
const SCREEN = /\/\/ writes: screen (\/\S+)/

const api = read("lib/api.ts")
const helpers = new Set()
for (const part of api.split(/\n(?=export (?:async )?(?:function|const) )/).slice(1)) {
  const name = /^export (?:async )?(?:function|const) (\w+)/.exec(part)[1]
  if (/method:\s*"(POST|PUT|PATCH|DELETE)"|\bjson\(\s*"(POST|PUT|PATCH|DELETE)"/.test(part) && !NOT_WRITES.test(name)) helpers.add(name)
}
if (helpers.size < 90) {
  console.error(`check-writes: only ${helpers.size} write helpers found in lib/api.ts; was it rewritten? Fix this script.`)
  process.exit(1)
}

const nav = read("lib/nav.ts")
const screens = [...nav.matchAll(/href: "([^"]+)"[^}\n]*needs: "write"/g)].map((m) => m[1])
const guarded = new Set([...nav.matchAll(/href: "([^"]+)"[^}\n]*needs: "\w+"/g)].map((m) => m[1]))
const linksTo = new RegExp(`["'\`](${screens.map((s) => s.replaceAll("/", "\\/")).join("|")})\\/?(?=["'\`?#])|\\bstocktakeMaterialHref\\(`)

function* files(dir) {
  for (const name of readdirSync(join(root, dir))) {
    const rel = `${dir}/${name}`
    if (statSync(join(root, rel)).isDirectory()) yield* files(rel)
    else if (/\.tsx?$/.test(name)) yield rel
  }
}

/** The names a file imports from lib/api (a word in the file's copy or a comment is not a use). */
function imported(text) {
  return [...text.matchAll(/import (?:type )?\{([^}]*)\} from "@\/lib\/api"/g)].flatMap((m) =>
    m[1].split(",").map((n) => n.trim().split(" as ")[0])
  )
}

const problems = []
const verdicts = new Map()

/** null when the file is in order, else what is wrong with it. */
function verdict(rel, trail = []) {
  if (verdicts.has(rel)) return verdicts.get(rel)
  const text = read(rel)
  let wrong = null
  const opened = OPENED.exec(text)
  const screen = SCREEN.exec(text)
  if (opened) {
    for (const by of opened[1].split(",").map((s) => s.trim())) {
      if (!existsSync(join(root, by))) wrong = `names ${by}, which does not exist`
      else if (!read(by).includes(`/${basename(rel).replace(/\.tsx?$/, "")}"`)) wrong = `names ${by}, which does not import it`
      else if (trail.includes(by)) wrong = `goes in a circle through ${by}`
      else {
        const above = verdict(by, [...trail, rel])
        if (above) wrong = `is opened from ${by}, which ${above}`
      }
      if (wrong) break
    }
  } else if (screen) {
    if (!guarded.has(screen[1])) wrong = `names the screen ${screen[1]}, which lib/nav.ts does not mark with needs`
  } else if (!GUARD.test(text)) wrong = "has no guard (WriteBtn, WriteOnly, WriteFields, useCanWrite) and no `// writes:` line"
  verdicts.set(rel, wrong)
  return wrong
}

let checked = 0
for (const rel of [...files("components"), ...files("app")]) {
  const text = read(rel)
  const uses = imported(text).filter((n) => helpers.has(n))
  const link = linksTo.exec(text.replace(/^\s*(\/\/|\*|\/\*).*$/gm, ""))
  if (uses.length === 0 && !link && !OPENED.test(text) && !SCREEN.test(text)) continue
  checked += 1
  const wrong = verdict(rel)
  if (wrong) problems.push(`${rel}  ${wrong}${uses.length ? `  [${uses.join(", ")}]` : link ? `  [link: ${link[0]}]` : ""}`)
}

if (problems.length > 0) {
  console.error(problems.join("\n"))
  console.error(`\n${problems.length} problem(s). See the top of scripts/check-writes.mjs.`)
  process.exit(1)
}
console.log(`check-writes: ok (${helpers.size} write helpers, ${checked} files)`)
