"""Run the actual rendered landing script with a tiny DOM/fetch harness, not a browser E2E."""

import json
import re
import shutil
import subprocess

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_landing_script_keeps_secret_out_of_urls_and_uses_rotated_csrf(settings):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js required to execute the actual landing JavaScript")
    settings.CSRF_COOKIE_NAME = "invite_csrf"
    response = APIClient().get(reverse("invitation-landing"))
    script = re.search(r"<script>(.*?)</script>", response.content.decode(), re.S).group(1)
    harness = r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = SCRIPT;
const ids = ["status", "inspect", "signup", "signin", "accept"];
const elements = Object.fromEntries(ids.map(id => [id,
  {hidden: true, textContent: "", reset() {}}]));
const calls = [];
const historyCalls = [];
const document = {cookie: "invite_csrf=initial", getElementById: id => elements[id]};
const context = vm.createContext({document,
  location: {hash: "#token=secret-only-in-memory", pathname: "/join/"},
  history: {replaceState: (...args) => historyCalls.push(args)}, URLSearchParams,
  FormData: class {
    constructor(form) {this.form = form;}
    [Symbol.iterator]() {return Object.entries(this.form.data)[Symbol.iterator]();}
  },
  fetch: async (url, options) => {
    calls.push({url, options, body: JSON.parse(options.body)});
    let data = {};
    if (url.endsWith("/inspect/")) data = {
      organization_name: "<img src=x onerror=bad>", registration_allowed: true};
    if (url.endsWith("/login/")) document.cookie = "invite_csrf=rotated";
    return {ok: true, status: 200, json: async () => data};
  }
});
async function settle() {await new Promise(resolve => setImmediate(resolve));}
(async () => {
  vm.runInContext(script, context);
  assert.equal(calls.length, 0); // GET/page load does not inspect or accept.
  assert.equal(historyCalls[0][2], "/join/");
  await elements.inspect.onclick();
  assert.equal(calls[0].url, "/api/v1/invitations/inspect/");
  assert.equal(elements.status.textContent, "دعوت به سازمان: <img src=x onerror=bad>");
  assert.equal(elements.signup.hidden, false);
  elements.signin.data = {username: "existing", password: "a-password"};
  elements.signin.onsubmit({preventDefault() {}, currentTarget: elements.signin});
  await settle();
  assert.equal(calls[1].url, "/api/v1/accounts/login/");
  assert.equal(calls[1].options.headers["X-CSRFToken"], "initial");
  assert.equal(calls[2].url, "/api/v1/invitations/accept/");
  assert.equal(calls[2].options.headers["X-CSRFToken"], "rotated");
  assert.equal(calls[2].body.token, "secret-only-in-memory");
  for (const call of calls) {
    assert.ok(call.url.startsWith("/api/v1/"));
    assert.ok(!call.url.includes("secret-only-in-memory"));
    assert.equal(call.options.credentials, "same-origin");
  }
  assert.equal(elements.signin.hidden, true);
  calls.length = 0;
  elements.signup.data = {username: "new", password: "a-password",
    password_confirm: "a-password", csrfmiddlewaretoken: "masked"};
  elements.signup.onsubmit({preventDefault() {}, currentTarget: elements.signup});
  await settle();
  assert.equal(calls[0].url, "/api/v1/invitations/register/");
  assert.deepEqual(calls[0].body, {username: "new", password: "a-password",
    password_confirm: "a-password", token: "secret-only-in-memory"});
  assert.equal(calls.length, 1); // Registration does not fabricate a logged-in session.
})().catch(error => {console.error(error); process.exitCode = 1;});
""".replace("SCRIPT", json.dumps(script))
    result = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
