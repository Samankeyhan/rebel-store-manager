import { afterEach, test } from "node:test"
import assert from "node:assert/strict"
import { askForLogin, can, csrfHeaders, loginHref, safeNext, setLoginAsker, setSession, writeIsForbidden } from "./session.ts"

const ready = (permissions) => ({ status: "ready", me: { user: { id: 1 }, permissions, csrf_token: "token" } })
afterEach(() => setSession({ status: "checking" }))

test("only a page of this app is opened after the login", () => {
  assert.equal(safeNext("/orders/view/?id=7"), "/orders/view/?id=7")
  assert.equal(safeNext("/"), "/")
  for (const bad of [
    null, "", "orders", "https://evil.example", "//evil.example", "/\\evil.example", "\\\\evil.example", "/\t/evil.example",
    "/..//evil.example", "/./\\evil.example", "javascript:alert(1)", " //evil.example", "/login", "/login/", "/login/?next=/orders/",
  ])
    assert.equal(safeNext(bad), "/", String(bad))
})

test("the login address carries the page, but not the dashboard or itself", () => {
  assert.equal(loginHref("/orders/?status=PAID"), "/login/?next=%2Forders%2F%3Fstatus%3DPAID")
  assert.equal(loginHref("/"), "/login/")
  assert.equal(loginHref("/login/"), "/login/")
})

test("a role that only reads can write nothing but its own account", () => {
  setSession(ready(["read"]))
  assert.equal(can("write"), false)
  assert.equal(writeIsForbidden("/orders"), true)
  assert.equal(writeIsForbidden("/auth/password"), false)
  setSession(ready(["read", "write", "manage_users"]))
  assert.equal(writeIsForbidden("/orders"), false)
  assert.equal(can("manage_users"), true)
})

test("without a session nothing is allowed and no token is sent", () => {
  for (const state of [{ status: "checking" }, { status: "error" }, { status: "anonymous", noUsers: true }]) {
    setSession(state)
    assert.equal(can("read"), false)
    assert.deepEqual(csrfHeaders(), { "X-Screens-Version": "2" })
  }
  setSession(ready(["read"]))
  assert.deepEqual(csrfHeaders(), { "X-Screens-Version": "2", "X-CSRF-Token": "token" })
})

test("calls that fail together ask once", async () => {
  assert.equal(await askForLogin(), false) // nobody to ask
  let asked = 0
  let answer
  const off = setLoginAsker(() => {
    asked += 1
    return new Promise((resolve) => (answer = resolve))
  })
  const both = Promise.all([askForLogin(), askForLogin()])
  answer(true)
  assert.deepEqual(await both, [true, true])
  assert.equal(asked, 1)
  const again = askForLogin()
  answer(false)
  assert.equal(await again, false)
  assert.equal(asked, 2)
  off()
  assert.equal(await askForLogin(), false)
})
