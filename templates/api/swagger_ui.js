"use strict";

const swaggerSettings = {{ settings|safe }};

// Read the CURRENT cookie for every mutation: login can rotate it after page load.
function readCookie(name) {
  const prefix = name + "=";
  const entry = document.cookie.split(";").map(value => value.trim())
    .find(value => value.startsWith(prefix));
  return entry ? decodeURIComponent(entry.slice(prefix.length)) : null;
}

const requestInterceptor = request => {
  const target = new URL(request.url, window.location.href);
  const sameOrigin = target.origin === window.location.origin;
  request.credentials = sameOrigin ? "same-origin" : "omit";
  const unsafe = !["GET", "HEAD", "OPTIONS", "TRACE"].includes((request.method || "GET").toUpperCase());
  // Replace even a differently-cased header supplied through Authorize. Duplicate
  // header names would otherwise combine a stale/manual token with the fresh one.
  const csrfHeader = "{{ csrf_header_name|escapejs }}";
  request.headers = request.headers || {};
  Object.keys(request.headers).forEach(name => {
    if (name.toLowerCase() === csrfHeader.toLowerCase()) delete request.headers[name];
  });
  if (sameOrigin && unsafe) {
    const token = readCookie("{{ csrf_cookie_name|escapejs }}");
    if (token) request.headers[csrfHeader] = token;
  }
  return request;
};

SwaggerUIBundle({
  ...swaggerSettings,
  url: "{{ schema_url|escapejs }}",
  dom_id: "#swagger-ui",
  presets: [SwaggerUIBundle.presets.apis],
  layout: "BaseLayout",
  requestInterceptor,
  persistAuthorization: false,
  validatorUrl: null,
});
