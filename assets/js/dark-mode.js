// Dark Mode Toggle
(function() {
  // Get saved theme or default to light
  const savedTheme = localStorage.getItem('theme') || 'light';

  // Apply saved theme immediately (before page renders)
  if (savedTheme === 'dark') {
    document.documentElement.setAttribute('data-theme', 'dark');
  }

  // Wait for DOM to be ready
  document.addEventListener('DOMContentLoaded', function() {
    // The button is part of _includes/masthead.html
    const toggleBtn = document.querySelector('.dark-mode-toggle');
    if (!toggleBtn) return;

    // Toggle function
    toggleBtn.addEventListener('click', function() {
      const currentTheme = document.documentElement.getAttribute('data-theme');
      const newTheme = currentTheme === 'dark' ? 'light' : 'dark';

      document.documentElement.setAttribute('data-theme', newTheme);
      localStorage.setItem('theme', newTheme);
    });

  });
})();
