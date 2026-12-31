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

export default { appCookies, keepLoginCookies };
