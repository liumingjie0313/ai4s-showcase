/* AI4S Portfolio · 主题切换 / 导航 / 时间轴交互 */
(function () {
  'use strict';

  var root = document.documentElement;
  var STORAGE_KEY = 'ai4s-theme';

  function applyTheme(theme) {
    root.setAttribute('data-theme', theme);
    var btn = document.querySelector('.theme-toggle');
    if (btn) btn.textContent = theme === 'dark' ? '\u2600' : '\u263D';
  }

  // 初始化主题：本地存储 > 系统偏好
  var saved = null;
  try { saved = localStorage.getItem(STORAGE_KEY); } catch (e) {}
  var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  applyTheme(saved || (prefersDark ? 'dark' : 'light'));

  document.addEventListener('DOMContentLoaded', function () {
    var toggle = document.querySelector('.theme-toggle');
    if (toggle) {
      toggle.addEventListener('click', function () {
        var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
        applyTheme(next);
        try { localStorage.setItem(STORAGE_KEY, next); } catch (e) {}
      });
    }

    // 移动端菜单
    var menuBtn = document.querySelector('.menu-toggle');
    var nav = document.querySelector('.nav');
    if (menuBtn && nav) {
      menuBtn.addEventListener('click', function () { nav.classList.toggle('open'); });
      nav.addEventListener('click', function (e) {
        if (e.target.tagName === 'A') nav.classList.remove('open');
      });
    }

    // 时间轴展开 / 收起（默认展开已完成项）
    document.querySelectorAll('.tl-item').forEach(function (item) {
      if (item.getAttribute('data-status') === 'completed' || item.getAttribute('data-status') === 'in_progress') {
        item.classList.add('open');
      }
      var head = item.querySelector('.tl-head');
      if (head) {
        head.addEventListener('click', function () { item.classList.toggle('open'); });
      }
    });

    // 平滑滚动到锚点（含从子页面返回）
    if (location.hash) {
      var target = document.querySelector(location.hash);
      if (target) setTimeout(function () { target.scrollIntoView(); }, 60);
    }
  });
})();
