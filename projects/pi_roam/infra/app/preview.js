// Keeps the login's cookie and the app's apart. The agent's code could use the
// login's to learn who visits, and to open the other previews.

// oauth2-proxy splits a big one into _0, _1 and so on. The rest is because a browser
// sends a cookie that has no name, only a value, as if the value were the whole cookie.
const LOGINS = /^[\s=]*__Host-sandbox(_\d+|_csrf)?\s*(=|;|$)/;

const isApps = (cookie) => !LOGINS.test(cookie);

function appCookies(r) {
  const cookies = (r.headersIn["Cookie"] || "").split(";").map((one) => one.trim());
  return cookies.filter((one) => one && isApps(one)).join("; ");
}

// Or the app could sign its visitor out
function keepLoginCookies(r) {
  const cookies = r.headersOut["Set-Cookie"];
  if (cookies) r.headersOut["Set-Cookie"] = cookies.filter(isApps);
}

// At any address, oauth2-proxy answers 403 if the visitor isn't in one of these, so a
// page could guess the email address. It decodes the names, so this does too.
const GUESSES = ["allowed_emails", "allowed_email_domains", "allowed_groups"];

const decoded = (text) =>
  text.replace(/%([0-9a-f]{2})/gi, (_, code) => String.fromCharCode(parseInt(code, 16)));

function guessesVisitor(r) {
  const names = (r.variables.args || "").split(/[&;]/).map((one) => one.split("=")[0]);
  return names.some((name) => GUESSES.includes(decoded(name))) ? "1" : "";
}

export default { appCookies, keepLoginCookies, guessesVisitor };
