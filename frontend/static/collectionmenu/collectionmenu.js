// The overlay has no core of its own. The parent hands it `__vpinWords` when the frame
// is built; until then - and on any install with no catalog - the English passed here
// is what shows.
function t(key, english, params) {
  const words = window.__vpinWords;
  const form = (entry) => entry && typeof entry === 'object'
    ? (Math.abs(Number(params && params.count)) === 1 && entry.one) || entry.other
    : entry;
  const said = form(words && words[key]) || form(english);
  return params ? said.replace(/\{(\w+)(:n)?\}/g, (whole, name, spec) => {
    if (params[name] === undefined) return whole;
    return spec && window.__vpinNumber ? window.__vpinNumber(params[name]) : params[name];
  }) : said;
}

// The shared menu look and its cursor live in /core/menus/menu-kit.js. This file says
// what each page holds and what its lines do.
let m = null;
let page = 'filters';
let ready = false;
let countWords = '';
let pagingWords = '';
let message = '';
let messageBad = false;
let nameField = null;
let releaseInputMode = null;

// Filter data
let collections = ['None'];
let letters = ['All'];
let themes = ['All'];
let types = ['All'];
let manufacturers = ['All'];
let years = ['All'];
// A rule names a step of half a star, 1 to 10, the scale a game is rated on.
const ratings = ['All', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10'];
const ratingModes = ['Exact', 'Or Higher'];
// The orders a collection can carry, in the order and with the labels the Manager offers.
const sortOptions = ['title', 'year', 'added', 'last_played', 'play_count',
                     'play_time_seconds', 'rating'];
const SORT_LABELS = {
  title: 'Title', year: 'Year', added: 'Date Added', last_played: 'Last Played',
  play_count: 'Play Count', play_time_seconds: 'Play Time', rating: 'Rating',
  // Not offered, but a curated collection reports it and the label has to say so.
  manual: 'Custom Order',
};
// The words for the tokens the filters are written in. `All` and `None` go to the API as
// they are - they mean "no filter" - so the token stays and only the label moves.
const WORD_KEYS = {
  'All': 'word.all',
  'Exact': 'frontend.collectionmenu.exact',
  'Or Higher': 'frontend.collectionmenu.higher',
  'Ascending': 'frontend.collectionmenu.ascending',
  'Descending': 'frontend.collectionmenu.descending',
  'Title': 'frontend.collectionmenu.title', 'Year': 'word.year',
  'Date Added': 'frontend.collectionmenu.date_added',
  'Last Played': 'frontend.collectionmenu.last_played',
  'Play Count': 'frontend.collectionmenu.play_count',
  'Play Time': 'frontend.collectionmenu.play_time',
  'Rating': 'word.rating',
  'Custom Order': 'frontend.collectionmenu.custom_order',
  'letter': 'frontend.collectionmenu.letter',
  'year': 'frontend.collectionmenu.year_2',
  'rating': 'frontend.collectionmenu.rating_2',
};
const word = (said) => WORD_KEYS[said] ? t(WORD_KEYS[said], said) : said;
const sortLabel = (token) => word(SORT_LABELS[token] || token);
const orderOptions = ['asc', 'desc'];
const DIRECTION_LABELS = { asc: 'Ascending', desc: 'Descending' };
// Which lists show something other than their stored value.
const OPTION_LABELS = { sortby: SORT_LABELS, orderby: DIRECTION_LABELS };
// The stars a step reads as: 1 is a half star, 7 is three and a half.
const starLabel = (step) => {
  const halves = Number(step);
  if (!halves) return step;
  return (halves >> 1 || '') + (halves % 2 ? '\u00bd' : '');
};
const ratingLabel = (token) => (token === 'All' ? word(token) : starLabel(token));
const directionLabel = (token) => word(DIRECTION_LABELS[token] || token);
// `None` is the token the menu sends for the whole library. Every other entry is a
// collection's own name, which no catalog translates.
const collectionLabel = (name) =>
  name === 'None' ? t('frontend.collectionmenu.all_games', 'All Games') : name;
const optionLabel = (type, value) => type === 'collection'
  ? collectionLabel(value)
  : type === 'rating' ? ratingLabel(value)
  : word((OPTION_LABELS[type] || {})[value] || value);

// Current selections
const at = {
  collection: 0, letter: 0, theme: 0, type: 0, manufacturer: 0, year: 0,
  rating: 0, ratingmode: 0, sortby: 0, orderby: 0,
};
let filterDisplayOverrides = {};

const choices = () => ({
  collection: collections, letter: letters, theme: themes, type: types,
  manufacturer: manufacturers, year: years, rating: ratings, ratingmode: ratingModes,
  sortby: sortOptions, orderby: orderOptions,
});

function setFilterDisplayOverrides(filterState = {}) {
  filterDisplayOverrides = {
    letter: filterState.letter || 'All',
    theme: filterState.theme || 'All',
    type: filterState.type || 'All',
    manufacturer: filterState.manufacturer || 'All',
    year: filterState.year || 'All',
    rating: String(filterState.rating || 'All'),
    ratingmode: filterState.rating_or_higher ? 'Or Higher' : 'Exact',
    sortby: filterState.sort || sortOptions[at.sortby] || 'title',
    orderby: filterState.order || orderOptions[at.orderby],
  };
}

function clearFilterDisplayOverrides() {
  filterDisplayOverrides = {};
}

function cabinetMode() {
  const layout = window.parent.vpin.layout;
  return !!(layout && layout.cabinet);
}

async function init() {
  const vpin = window.parent.vpin;
  collections = collections.concat(await vpin.call('get_collections'));
  letters = letters.concat(await vpin.call('get_filter_letters'));
  themes = themes.concat(await vpin.call('get_filter_themes'));
  types = types.concat(await vpin.call('get_filter_types'));
  manufacturers = manufacturers.concat(await vpin.call('get_filter_manufacturers'));
  years = years.concat(await vpin.call('get_filter_years'));

  const currentCollection = await vpin.call('get_current_collection');
  at.collection = Math.max(0, collections.indexOf(currentCollection));

  const currentFilters = await vpin.callInternal('get_current_filter_state');
  at.letter = Math.max(0, letters.indexOf(currentFilters.letter || 'All'));
  at.theme = Math.max(0, themes.indexOf(currentFilters.theme || 'All'));
  at.type = Math.max(0, types.indexOf(currentFilters.type || 'All'));
  at.manufacturer = Math.max(0, manufacturers.indexOf(currentFilters.manufacturer || 'All'));
  at.year = Math.max(0, years.indexOf(currentFilters.year || 'All'));
  at.rating = Math.max(0, ratings.indexOf(String(currentFilters.rating || 'All')));
  at.ratingmode = ratings[at.rating] === 'All' ? 0 : (currentFilters.rating_or_higher ? 1 : 0);

  const currentSort = await vpin.callInternal('get_current_sort_state');
  at.sortby = Math.max(0, sortOptions.indexOf(currentSort));
  const currentOrder = await vpin.callInternal('get_current_order_state');
  at.orderby = Math.max(0, orderOptions.indexOf(currentOrder));

  if (currentCollection && currentCollection !== 'None') {
    setFilterDisplayOverrides({
      ...currentFilters,
      sort: currentSort || sortOptions[0],
      order: currentOrder || orderOptions[0],
    });
  }
  vpin.call('console_out', 'Collection menu filters loaded');
}

window.parent.vpin.registerOverlayHandler('collectionMenu', handleInput);

window.addEventListener('message', (event) => {
  const data = event.data;
  if (data && data.event === 'reset state' && m) {
    m.shutList();
    leaveName();
    page = 'filters';
    m.at = 0;
    say('');
    draw();
  }
});

function ensureMenu() {
  if (m || !window.VpinMenu || !document.body) return;
  m = window.VpinMenu.create(document.body, {
    t,
    kind: 'collection',
    plate: plate(),
    cabinet: cabinetMode,
    select: (index, line) => choose(line),
    back: goBack,
    close: closeMenu,
  });
}

const plate = () => t('frontend.collectionmenu.plate', 'Collections');

function closeMenu() {
  window.parent.vpin.toggleOverlay('collectionMenu');
}

function goBack() {
  if (page === 'name') {
    leaveName();
    draw();
  } else {
    closeMenu();
  }
}

function handleInput(input) {
  if (!m || !ready) return;
  if (page === 'name') {
    if (input === 'select') saveCurrentFilter();
    else if (input === 'back') goBack();
    return;
  }
  if (m.open) {
    switch (input) {
      case 'previous': m.moveBy(-1); break;
      case 'next': m.moveBy(1); break;
      case 'page_previous': m.open.jump(-7); break;
      case 'page_next': m.open.jump(7); break;
      case 'select': m.select(); break;
      case 'back': m.shutList(); break;
    }
    return;
  }
  switch (input) {
    case 'previous':
    case 'page_previous':
      m.moveBy(-1);
      break;
    case 'next':
    case 'page_next':
      m.moveBy(1);
      break;
    case 'select':
      m.select();
      break;
    case 'back':
    case 'menu':
    case 'collection_menu':
      closeMenu();
      break;
  }
}

function say(text, failed = false) {
  message = text;
  messageBad = failed;
  paintCount();
}

async function updatePagingState() {
  const state = await window.parent.vpin.callInternal('get_paging_state');
  if (!state) return;
  pagingWords = state.group === 'sort'
    ? t('frontend.collectionmenu.pages', 'Pages by {kind}', { kind: word(state.kind) })
    : t('frontend.collectionmenu.pages_time', 'Pages {size} at a time', { size: state.size });
  paintCount();
}

function showCount(count) {
  countWords = t('frontend.collectionmenu.games',
    { one: '{count} game', other: '{count} games' }, { count });
  paintCount();
}

function updateTableCount() {
  showCount(window.parent.vpin.tableData ? window.parent.vpin.tableData.length : 0);
}

// The line under the list: how many games are showing, or what the last save said, and
// what a page press will do. It is written in place so a count that arrives late does
// not redraw the page under the cursor.
function paintCount() {
  const row = m && m.root.querySelector('#vm-count');
  if (!row || row.children.length < 2) return;
  const [first, second] = row.children;
  first.id = 'table-count';
  second.id = 'paging-state';
  first.textContent = message || countWords;
  first.classList.toggle('bad', !!message && messageBad);
  second.textContent = pagingWords;
}

function nameForChoices() {
  const parts = [];
  if (at.letter > 0) {
    parts.push(t('frontend.collectionmenu.named_starting_with', 'Starting with {letter}',
                 { letter: letters[at.letter] }));
  }
  for (const [values, index] of [[themes, at.theme], [types, at.type],
                                 [manufacturers, at.manufacturer], [years, at.year]]) {
    if (index > 0) parts.push(word(values[index]));
  }
  if (at.rating > 0) {
    const halves = Number(ratings[at.rating]);
    const floor = ratingModes[at.ratingmode] === 'Or Higher';
    if (halves % 2) {
      const count = starLabel(halves);
      parts.push(floor
        ? t('frontend.collectionmenu.named_halves_plus', '{count}+ Stars', { count })
        : t('frontend.collectionmenu.named_halves', '{count} Stars', { count }));
    } else {
      const count = halves / 2;
      parts.push(floor
        ? t('frontend.collectionmenu.named_stars_plus', '{count}+ Stars', { count })
        : t('frontend.collectionmenu.named_stars',
            { one: '{count} Star', other: '{count} Stars' }, { count }));
    }
  }
  if (!parts.length) {
    parts.push(t('frontend.collectionmenu.named_by_sort', 'By {sort}',
                 { sort: sortLabel(sortOptions[at.sortby]) }));
    if (at.orderby > 0) parts.push(directionLabel(orderOptions[at.orderby]));
  }
  return parts.join(t('frontend.collectionmenu.list_join', ', '));
}

async function showAsCurrent(name) {
  await window.parent.vpin.call('set_tables_by_collection', name);
  collections = ['None'].concat(await window.parent.vpin.call('get_collections'));
  at.collection = Math.max(0, collections.indexOf(name));
  draw();
}

async function keepAsCollection() {
  const chosen = getSelectedFilterValues();
  const result = await window.parent.vpin.callInternal('keep_filter_collection',
    nameForChoices(), chosen.letter, chosen.theme, chosen.type, chosen.manufacturer,
    chosen.year, sortOptions[at.sortby], chosen.rating, chosen.rating_or_higher,
    orderOptions[at.orderby]);
  if (!result || !result.success) {
    say(result ? result.message : '', true);
    return;
  }
  say(result.already
    ? t('frontend.collectionmenu.save_exists', 'Already saved as {name}', { name: result.name })
    : t('frontend.collectionmenu.saved_as', 'Saved as {name}', { name: result.name }));
  await showAsCurrent(result.name);
}

// A save is offered only where something is chosen and the list is not already a
// collection of its own.
function somethingChosen() {
  return at.collection === 0
    && [at.letter, at.theme, at.type, at.manufacturer, at.year, at.rating, at.sortby,
        at.orderby].some((index) => index > 0);
}

function shown(key) {
  const over = filterDisplayOverrides;
  switch (key) {
    case 'collection': return collectionLabel(collections[at.collection]);
    case 'letter': return word(over.letter || letters[at.letter]);
    case 'theme': return word(over.theme || themes[at.theme]);
    case 'type': return word(over.type || types[at.type]);
    case 'manufacturer': return word(over.manufacturer || manufacturers[at.manufacturer]);
    case 'year': return word(over.year || years[at.year]);
    case 'rating': return ratingLabel(over.rating || ratings[at.rating]);
    case 'ratingmode': return word(over.ratingmode || ratingModes[at.ratingmode]);
    case 'sortby': return sortLabel(over.sortby || sortOptions[at.sortby]);
    default: return directionLabel(over.orderby || orderOptions[at.orderby]);
  }
}

const ROWS = [
  ['collection', 'frontend.collectionmenu.collections', 'Collections:'],
  ['letter', 'frontend.collectionmenu.starting_letter', 'Starting Letter:'],
  ['theme', 'frontend.collectionmenu.theme', 'Theme:'],
  ['type', 'frontend.collectionmenu.type', 'Type:'],
  ['manufacturer', 'frontend.collectionmenu.manufacturer', 'Manufacturer:'],
  ['year', 'frontend.collectionmenu.year_label', 'Year:'],
  ['rating', 'frontend.collectionmenu.rating_label', 'Rating:'],
  ['ratingmode', 'frontend.collectionmenu.rating_mode', 'Rating Mode:'],
  ['sortby', 'frontend.collectionmenu.sort', 'Sort By:'],
  ['orderby', 'frontend.collectionmenu.order', 'Order By:'],
];

function draw() {
  if (!m) return;
  if (page === 'name') {
    m.draw({
      plate: plate(),
      first: false,
      title: t('frontend.collectionmenu.save_title', 'Save as Collection'),
      field: nameField,
      noteFixed: true,
      lines: [
        { id: 'save-name-item', text: t('word.save', 'Save'), note: '' },
        { id: 'cancel-name-item', text: t('word.cancel', 'Cancel') },
      ],
    });
    return;
  }
  const lines = ROWS.map(([key, catalogKey, english], i) => ({
    id: key + '-item', text: t(catalogKey, english), value: shown(key), list: key,
    apart: i === 1,
  }));
  if (somethingChosen()) {
    lines.push({
      id: 'save-filter-item',
      text: cabinetMode()
        ? t('frontend.collectionmenu.save_confirm', 'Save as Collection')
        : t('frontend.collectionmenu.save_menu', 'Save as Collection\u2026'),
      apart: true,
    });
  }
  lines.push({ id: 'close-item', text: t('word.close', 'Close'), apart: !somethingChosen() });
  m.draw({ plate: plate(), lines, count: ['', ''], spare: somethingChosen() ? 0 : 1 });
  updateTableCount();
  updatePagingState();
}

window.__vpinWordsChanged = () => {
  if (m && ready) draw();
};

function getSelectedFilterValues() {
  if (ratings[at.rating] === 'All') at.ratingmode = 0;
  const ratingValue = ratings[at.rating];
  return {
    letter: letters[at.letter],
    theme: themes[at.theme],
    type: types[at.type],
    manufacturer: manufacturers[at.manufacturer],
    year: years[at.year],
    rating: ratingValue,
    rating_or_higher: ratingValue !== 'All' && ratingModes[at.ratingmode] === 'Or Higher',
  };
}

async function applyCurrentFiltersAndBroadcast() {
  clearFilterDisplayOverrides();
  const filters = getSelectedFilterValues();
  const count = await window.parent.vpin.callInternal(
    'apply_filters', filters.letter, filters.theme, filters.type, filters.manufacturer,
    filters.year, filters.rating, filters.rating_or_higher);
  await window.parent.vpin.callInternal('apply_sort', sortOptions[at.sortby],
                                         orderOptions[at.orderby]);
  window.parent.vpin.sendMessageToAllWindowsIncSelf({
    type: 'TableDataChange',
    index: 0,
    filters,
    sort: sortOptions[at.sortby],
    order: orderOptions[at.orderby],
  });
  return count;
}

// What a line does on Select: a list line opens its list, the rest act.
function choose(line) {
  if (!line) return;
  if (line.list) {
    const key = line.list;
    const options = choices()[key];
    m.openList(options.map((value) => optionLabel(key, value)), at[key],
               (index) => apply(key, index));
  } else if (line.id === 'save-filter-item') {
    if (cabinetMode()) keepAsCollection();
    else openName();
  } else if (line.id === 'close-item') {
    closeMenu();
  } else if (line.id === 'save-name-item') {
    saveCurrentFilter();
  } else if (line.id === 'cancel-name-item') {
    goBack();
  }
}

async function apply(key, index) {
  message = '';
  const value = choices()[key][index];
  if (key === 'collection') {
    await applyCollection(index, value);
    return;
  }
  at[key] = index;
  if (key === 'ratingmode' && ratings[at.rating] === 'All') at.ratingmode = 0;
  if (key === 'sortby' || key === 'orderby') {
    if (at.collection !== 0) filterDisplayOverrides[key] = key === 'sortby' ? sortOptions[index] : orderOptions[index];
  } else {
    at.collection = 0;
    if (key === 'rating' && value === 'All') at.ratingmode = 0;
  }
  draw();
  const count = (key === 'sortby' || key === 'orderby')
    ? await applySortOnly()
    : await applyCurrentFiltersAndBroadcast();
  showCount(count);
  window.parent.vpin.call('console_out', `Filter applied: ${key} = ${value}`);
}

async function applySortOnly() {
  const count = await window.parent.vpin.callInternal('apply_sort', sortOptions[at.sortby],
                                                       orderOptions[at.orderby]);
  window.parent.vpin.sendMessageToAllWindowsIncSelf({
    type: 'TableDataChange',
    index: 0,
    sort: sortOptions[at.sortby],
    order: orderOptions[at.orderby],
  });
  return count;
}

function clearChoices() {
  for (const key of ['letter', 'theme', 'type', 'manufacturer', 'year', 'rating',
                     'ratingmode', 'sortby', 'orderby']) at[key] = 0;
}

async function applyCollection(index, value) {
  const vpin = window.parent.vpin;
  at.collection = index;
  clearFilterDisplayOverrides();
  if (value === 'None') {
    clearChoices();
    await vpin.call('get_tables', true);
    vpin.sendMessageToAllWindowsIncSelf({ type: 'TableDataChange', index: 0, collection: 'None' });
  } else {
    await vpin.call('set_tables_by_collection', value);
    await vpin.call('get_tables');
    const filterState = await vpin.callInternal('get_current_filter_state');
    const sortState = await vpin.callInternal('get_current_sort_state');
    const orderState = await vpin.callInternal('get_current_order_state');
    if (filterState && filterState.letter !== null) {
      const index0 = (values, token) => Math.max(0, values.indexOf(token));
      at.letter = index0(letters, filterState.letter);
      at.theme = index0(themes, filterState.theme);
      at.type = index0(types, filterState.type);
      at.manufacturer = index0(manufacturers, filterState.manufacturer);
      at.year = index0(years, filterState.year);
      at.rating = index0(ratings, String(filterState.rating || 'All'));
      at.ratingmode = ratings[at.rating] === 'All' ? 0 : (filterState.rating_or_higher ? 1 : 0);
      if (sortState && sortOptions.includes(sortState)) at.sortby = sortOptions.indexOf(sortState);
      if (orderState && orderOptions.includes(orderState)) at.orderby = orderOptions.indexOf(orderState);
      setFilterDisplayOverrides({
        ...filterState,
        sort: sortState || sortOptions[0],
        order: orderState || orderOptions[0],
      });
    } else {
      clearChoices();
    }
    vpin.sendMessageToAllWindowsIncSelf({ type: 'TableDataChange', index: 0, collection: value });
  }
  draw();
  closeMenu();
}

// Typing owns the keys while the name is up. Without that the arrows drive the menu
// behind the field and Enter fires Select instead of reaching it.
function openName() {
  if (!nameField) {
    nameField = document.createElement('input');
    nameField.id = 'cm-name';
    nameField.type = 'text';
    nameField.maxLength = 80;
    nameField.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') saveCurrentFilter();
    });
  }
  nameField.value = nameForChoices();
  nameField.placeholder = t('frontend.collectionmenu.name_collection', 'Name the collection');
  page = 'name';
  m.at = 0;
  draw();
  nameField.focus();
  nameField.select();
  if (!releaseInputMode) releaseInputMode = window.parent.vpin.pushInputMode('text');
}

function leaveName() {
  page = 'filters';
  m.at = 0;
  if (releaseInputMode) releaseInputMode();
  releaseInputMode = null;
}

async function saveCurrentFilter() {
  const filterName = nameField.value.trim();
  if (!filterName) {
    m.setNote(t('frontend.collectionmenu.name_collection', 'Name the collection'));
    m.root.querySelector('#vm-note').className = 'bad';
    return;
  }
  const chosen = getSelectedFilterValues();
  const result = await window.parent.vpin.call('save_filter_collection',
    filterName, chosen.letter, chosen.theme, chosen.type, chosen.manufacturer, chosen.year,
    sortOptions[at.sortby], chosen.rating, chosen.rating_or_higher, orderOptions[at.orderby]);
  if (result.success) {
    leaveName();
    await showAsCurrent(filterName);
    say(t('frontend.collectionmenu.saved_as', 'Saved as {name}', { name: filterName }));
  } else {
    m.setNote(result.message);
    m.root.querySelector('#vm-note').className = 'bad';
  }
}

window.addEventListener('load', async () => {
  ensureMenu();
  await init();
  ready = true;
  draw();
});
