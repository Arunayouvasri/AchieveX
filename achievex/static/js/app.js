(function () {
  function setAuthMode(mode) {
    var register = mode === "register";
    var loginForm = document.getElementById("login-form");
    var registerForm = document.getElementById("register-form");
    var title = document.getElementById("auth-title");
    var subtitle = document.getElementById("auth-subtitle");
    var tabs = document.querySelector(".auth-tabs");
    if (!loginForm || !registerForm || !title || !subtitle || !tabs) return;

    loginForm.hidden = register;
    registerForm.hidden = !register;
    tabs.classList.toggle("register-mode", register);
    document.querySelectorAll("[data-auth-mode]").forEach(function (button) {
      button.setAttribute("aria-selected", String(button.dataset.authMode === mode));
      button.classList.toggle("auth-tab-active", button.dataset.authMode === mode);
    });
    title.textContent = register ? "Create your account" : "Welcome back";
    subtitle.textContent = register
      ? "A personal home for every achievement."
      : "Sign in to pick up where you left off.";
    var switcher = document.getElementById("auth-switch");
    if (switcher) {
      switcher.innerHTML = register
        ? 'Already have an account? <button type="button" data-auth-mode="login">Sign in</button>'
        : 'New to AchieveX? <button type="button" data-auth-mode="register">Create an account</button>';
    }
  }

  document.addEventListener("click", function (event) {
    var dismiss = event.target.closest(".flash-close");
    if (dismiss) dismiss.closest(".flash").remove();

    var authButton = event.target.closest("[data-auth-mode]");
    if (authButton) {
      setAuthMode(authButton.dataset.authMode);
      var url = new URL(window.location.href);
      url.searchParams.set("mode", authButton.dataset.authMode);
      window.history.replaceState({}, "", url);
    }

    var navToggle = event.target.closest(".nav-toggle");
    if (navToggle) {
      var open = document.body.classList.toggle("nav-open");
      navToggle.setAttribute("aria-expanded", String(open));
    }

    var workspaceToggle = event.target.closest(".workspace-menu-toggle");
    if (workspaceToggle) {
      var sidebarOpen = document.body.classList.toggle("sidebar-open");
      workspaceToggle.setAttribute("aria-expanded", String(sidebarOpen));
    }
    if (document.body.classList.contains("sidebar-open") &&
        !event.target.closest(".sidebar") &&
        !event.target.closest(".workspace-menu-toggle")) {
      document.body.classList.remove("sidebar-open");
      var toggle = document.querySelector(".workspace-menu-toggle");
      if (toggle) toggle.setAttribute("aria-expanded", "false");
    }

    var form = event.target.closest("form[data-confirm]");
    if (form && !window.confirm(form.dataset.confirm)) event.preventDefault();
  });

  document.addEventListener("change", function (event) {
    if (event.target.id === "certificate-file" && event.target.files.length) {
      var output = document.getElementById("selected-file");
      if (output) output.textContent = event.target.files[0].name;
    }
  });

  document.addEventListener("dragover", function (event) {
    var dropzone = event.target.closest(".dropzone");
    if (dropzone) {
      event.preventDefault();
      dropzone.classList.add("drag-over");
    }
  });

  document.addEventListener("dragleave", function (event) {
    var dropzone = event.target.closest(".dropzone");
    if (dropzone) dropzone.classList.remove("drag-over");
  });

  document.addEventListener("drop", function (event) {
    var dropzone = event.target.closest(".dropzone");
    if (!dropzone) return;
    event.preventDefault();
    dropzone.classList.remove("drag-over");
    var fileInput = document.getElementById("certificate-file");
    if (!fileInput || !event.dataTransfer.files.length) return;
    fileInput.files = event.dataTransfer.files;
    fileInput.dispatchEvent(new Event("change", { bubbles: true }));
  });

  document.addEventListener("submit", function (event) {
    if (event.target.id !== "upload-form") return;
    var button = document.getElementById("upload-submit");
    if (button) {
      button.disabled = true;
      button.textContent = "Uploading securely…";
    }
  });

  window.AchieveX = { setAuthMode: setAuthMode };
})();
