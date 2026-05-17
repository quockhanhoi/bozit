(function () {
  'use strict';

  var REDIRECT_URL = 'about:blank';
  var CHECK_INTERVAL = 800;

  var _devtoolsOpen = false;
  var _warned = false;

  (function unlockJsGate() {
    var gate = document.getElementById('noscript-gate');
    if (gate) gate.remove();
    document.documentElement.classList.add('js-enabled');
  })();

  function nuke() {
    if (_warned) return;
    _warned = true;
    document.documentElement.innerHTML = `
      <div style="background:#000;color:red;height:100vh;display:flex;align-items:center;justify-content:center;font-family:sans-serif;font-weight:bold;font-size:24px">
        ⚠️ ACCESS DENIED: HACKING ATTEMPT DETECTED
      </div>
    `;
    try { window.location.replace(REDIRECT_URL); } catch (e) { window.location.href = REDIRECT_URL; }
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (_warned) return;
    if (sessionStorage.getItem('_minato_verified')) {
       checkWindowSize();
       debuggerTrap();
       return;
    }
    var overlay = document.createElement("div");
    overlay.id = "minato-sec-overlay";
    overlay.style.position = "fixed";
    overlay.style.inset = "0";
    overlay.style.backgroundColor = "#020617";
    overlay.style.zIndex = "2147483647"; 
    overlay.style.display = "flex";
    overlay.style.flexDirection = "column";
    overlay.style.alignItems = "center";
    overlay.style.justifyContent = "center";
    overlay.style.fontFamily = "Inter, sans-serif";
    overlay.style.transition = "opacity 0.6s ease";
    var style = document.createElement("style");
    style.innerHTML = `
      @keyframes secspin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
      .sec-pulse { animation: secpulse 1.5s infinite; }
      @keyframes secpulse { 0% { opacity: 0.6; } 50% { opacity: 1; text-shadow: 0 0 10px rgba(99,102,241,0.5); } 100% { opacity: 0.6; } }
      body { overflow: hidden !important; } 
    `;
    document.head.appendChild(style);

    var num1 = Math.floor(Math.random() * 10) + 1;
    var num2 = Math.floor(Math.random() * 10) + 1;
    var answer = num1 + num2;

    overlay.innerHTML = `
       <div style="width:60px; height:60px; border:4px solid rgba(99,102,241,0.2); border-top-color:#6366f1; border-radius:50%; animation:secspin 1s linear infinite; margin-bottom: 24px; box-shadow: 0 0 15px rgba(99,102,241,0.3)"></div>
       <h2 class="sec-pulse" style="font-size:28px; font-weight:800; color:#fff; margin-bottom:12px; letter-spacing:1px">Security Verification</h2>
       <p style="color:#94a3b8; font-size:15px; max-width: 400px; text-align: center; line-height:1.6; margin-bottom: 20px">
         Vui lòng giải phép tính sau để tiếp tục:<br>
         <strong style="color:#fff; font-size:22px; margin: 10px 0; display: block">${num1} + ${num2} = ?</strong>
       </p>
       <div style="display:flex; gap:10px; margin-bottom: 20px">
         <input type="number" id="sec-answer" style="background:rgba(255,255,255,0.05); border:1px solid rgba(99,102,241,0.3); color:#fff; padding:12px; border-radius:12px; width:100px; text-align:center; outline:none; font-size:18px" placeholder="?">
         <button id="sec-verify" style="background:linear-gradient(135deg, #6366f1, #8b5cf6); color:#fff; border:none; padding:12px 24px; border-radius:12px; font-weight:800; cursor:pointer; transition:0.3s; box-shadow: 0 4px 15px rgba(99,102,241,0.3)">VERIFY</button>
       </div>
       <p id="sec-error" style="color:#ef4444; font-size:13px; font-weight: 700; margin-top:10px; display:none">Kết quả không chính xác, vui lòng thử lại!</p>
       <p style="margin-top:20px; font-size:11px; opacity:0.5; font-family:monospace; color:#94a3b8; letter-spacing: 2px">MINATO SHIELD ACTIVE</p>
    `;
    document.body.appendChild(overlay);

    document.getElementById('sec-verify').onclick = function() {
      var userVal = parseInt(document.getElementById('sec-answer').value);
      if (userVal === answer) {
        sessionStorage.setItem('_minato_verified', 'true');
        document.body.style.overflow = ''; 
        overlay.style.opacity = '0';
        setTimeout(function () {
          if (overlay.parentNode) overlay.remove();
        }, 600);
      } else {
        var err = document.getElementById('sec-error');
        err.style.display = 'block';
        setTimeout(function(){ err.style.display = 'none'; }, 2000);
        document.getElementById('sec-answer').value = '';
        document.getElementById('sec-answer').focus();
      }
    };

    checkWindowSize();
    debuggerTrap();
  });

  (function () {
    var noop = function () {};
    var warned = false;
    var fakeWarn = function () {
      if (!warned) {
        warned = true;
        Object.defineProperty(window, '_trap', {
          get: function () { nuke(); return undefined; }
        });
      }
    };
    try {
      window.console = {
        log: noop, warn: noop, error: noop, info: noop,
        debug: noop, dir: noop, table: noop, trace: noop,
        group: noop, groupEnd: noop, clear: noop, count: noop,
        assert: noop, time: noop, timeEnd: noop,
        _warn: fakeWarn
      };
    } catch (e) {}
  })();

  document.addEventListener('keydown', function (e) {
    var k = e.keyCode;
    var ctrl = e.ctrlKey || e.metaKey;
    var shift = e.shiftKey;

    if (k === 123) { e.preventDefault(); e.stopPropagation(); return false; }
    if (ctrl && shift && (k === 73 || k === 74 || k === 67)) { e.preventDefault(); e.stopPropagation(); return false; }
    if (ctrl && shift && k === 75) { e.preventDefault(); e.stopPropagation(); return false; }
    if (ctrl && !shift && k === 85) { e.preventDefault(); e.stopPropagation(); return false; }
    if (ctrl && !shift && k === 83) { e.preventDefault(); e.stopPropagation(); return false; }
    if (ctrl && !shift && k === 80) { e.preventDefault(); e.stopPropagation(); return false; }
    if (ctrl && !shift && k === 65) { e.preventDefault(); e.stopPropagation(); return false; }
  }, true);

  document.addEventListener('contextmenu', function (e) {
    e.preventDefault();
    e.stopPropagation();
    return false;
  }, true);

  document.addEventListener('dragstart', function (e) {
    e.preventDefault();
    return false;
  }, true);

  function checkWindowSize() {
    var widthDiff = window.outerWidth - window.innerWidth;
    var heightDiff = window.outerHeight - window.innerHeight;
    if (widthDiff > 160 || heightDiff > 160) {
      if (!_devtoolsOpen) {
        _devtoolsOpen = true;
        nuke();
      }
    } else {
      _devtoolsOpen = false;
    }
  }

  function debuggerTrap() {
    var start = new Date();
    (function check() {})['constructor']('debugger')['call']();
    var elapsed = new Date() - start;
    if (elapsed > 100) {
      nuke();
    }
  }

  function objectDetect() {
    var devtools = { open: false, orientation: null };
    var threshold = 160;
    Object.defineProperty(devtools, 'id', {
      get: function () {
        devtools.open = true;
        nuke();
      }
    });
  }

  if (window.top !== window.self) {
    window.top.location = window.self.location;
  }

  document.onkeyup = function (e) {
    if (e.altKey && e.keyCode === 68) {
      e.preventDefault();
      return false;
    }
  };

    var TRUSTED_SCRIPTS = (function () {
    var origins = [window.location.origin];
    var trusted = [
      '/static/',
      'fonts.googleapis.com',
      'cdnjs.cloudflare.com',
      'cdn.jsdelivr.net',
      'unpkg.com'
    ];
    var existing = document.querySelectorAll('script[src]');
    var whitelist = [];
    for (var i = 0; i < existing.length; i++) {
      whitelist.push(existing[i].src);
    }
    return { origins: origins, trusted: trusted, whitelist: whitelist };
  })();

  function isScriptTrusted(scriptEl) {
    if (!scriptEl.src) return true;
    var src = scriptEl.src;
    for (var i = 0; i < TRUSTED_SCRIPTS.whitelist.length; i++) {
      if (src === TRUSTED_SCRIPTS.whitelist[i]) return true;
    }
    for (var j = 0; j < TRUSTED_SCRIPTS.origins.length; j++) {
      if (src.indexOf(TRUSTED_SCRIPTS.origins[j]) === 0) return true;
    }
    for (var k = 0; k < TRUSTED_SCRIPTS.trusted.length; k++) {
      if (src.indexOf(TRUSTED_SCRIPTS.trusted[k]) !== -1) return true;
    }
    if (src.indexOf('chrome-extension://') === 0) return false;
    if (src.indexOf('moz-extension://') === 0) return false;
    if (src.indexOf('extension://') !== -1) return false;
    return false;
  }

  function scanForInjectedScripts() {
    var allScripts = document.querySelectorAll('script');
    for (var i = 0; i < allScripts.length; i++) {
      var s = allScripts[i];
      if (s.dataset._secChecked) continue;
      s.dataset._secChecked = '1';
      if (!isScriptTrusted(s)) {
        try { s.remove(); } catch (e) {}
      }
    }
  }

  function scanForInjectedElements() {
    var suspiciousSelectors = [
      'iframe[src*="extension://"]',
      'div[class*="grammarly"]',
      'div[data-grammarly-shadow-root]',
      'link[href*="chrome-extension://"]',
      'link[href*="moz-extension://"]',
      'style[data-styled]',
    ];
    for (var i = 0; i < suspiciousSelectors.length; i++) {
      var nodes = document.querySelectorAll(suspiciousSelectors[i]);
      for (var j = 0; j < nodes.length; j++) {
        try { nodes[j].remove(); } catch (e) {}
      }
    }
  }

  if (typeof MutationObserver !== 'undefined') {
    var observer = new MutationObserver(function (mutations) {
      for (var i = 0; i < mutations.length; i++) {
        var added = mutations[i].addedNodes;
        for (var j = 0; j < added.length; j++) {
          var node = added[j];
          if (node.nodeType !== 1) continue;
          if (node.tagName === 'SCRIPT' && !isScriptTrusted(node)) {
            try { node.remove(); } catch (e) {}
          }
          if (node.tagName === 'IFRAME') {
            var iframeSrc = node.src || '';
            if (iframeSrc.indexOf('extension://') !== -1) {
              try { node.remove(); } catch (e) {}
            }
          }
          if (node.tagName === 'LINK') {
            var linkHref = node.href || '';
            if (linkHref.indexOf('extension://') !== -1) {
              try { node.remove(); } catch (e) {}
            }
          }
        }
      }
    });
    observer.observe(document.documentElement, { childList: true, subtree: true });
  }

  scanForInjectedScripts();
  scanForInjectedElements();
  checkWindowSize();
  debuggerTrap();

  (function initDebugger() {
    function block() {
      if (_warned) return;
      var start = new Date();
      (function(){})['constructor']('debugger')();
      if (new Date() - start > 100) {
        nuke();
      } else {
        setTimeout(block, 50);
      }
    }
    block();
  })();

  var _interval = setInterval(function () {
    try {
      checkWindowSize();
      debuggerTrap();
      scanForInjectedScripts();
    } catch (e) {}
  }, CHECK_INTERVAL);

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      _devtoolsOpen = false;
    }
  });

  try {
    var _origEval = window.eval;
    window.eval = function (code) {
      return _origEval.call(window, code);
    };
  } catch (e) {}

  window.addEventListener('beforeunload', function () {
    clearInterval(_interval);
  });

})();