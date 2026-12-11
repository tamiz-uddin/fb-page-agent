// Applies the saved theme before first paint, so light-theme users see no dark flash.
// A separate file (not inline) because the Content-Security-Policy allows scripts from 'self' only.
try {
  var t = localStorage.getItem("pa-theme");
  if (t === "light" || (t === "system" && matchMedia("(prefers-color-scheme: light)").matches)) {
    document.documentElement.classList.replace("dark", "light");
  }
} catch (e) {}
