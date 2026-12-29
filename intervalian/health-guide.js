document.querySelectorAll('.switch select').forEach(function (select) {
  select.addEventListener('change', function () {
    // A guide has the same section ids in every language, but the other phone's guide has different ones.
    location.href = select.value + (select.name === 'language' ? location.hash : '');
  });
});
// After Back, browsers can still show the choice that led away from this page.
addEventListener('pageshow', function () {
  document.querySelectorAll('.switch option').forEach(function (option) {
    if (option.defaultSelected) option.selected = true;
  });
});
