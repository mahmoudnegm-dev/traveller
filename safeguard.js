/* SafeGuard 360 - the pages that talk to /api/safety.
   One file for the three pages; the page says which one it is in
   <html data-page="safety|case|ops">. English is the source text and every
   string has an Arabic twin, so switching language never leaves a dialog or
   an error message behind in English. */
(function () {
  'use strict';

  // The API base. On the live site the pages are static files on the site's
  // host and the API is the traveller deployment; on a preview deployment the
  // pages and the API are the same origin, so the preview tests itself
  // instead of calling production.
  var API = (function () {
    var host = (location.hostname || '').toLowerCase();
    if (host.indexOf('smart-ai.runasp.net') >= 0) {
      return 'https://traveller-kappa-beige.vercel.app';
    }
    if (host.indexOf('vercel.app') >= 0) return location.origin;
    return 'https://traveller-kappa-beige.vercel.app';
  })();
  var TOKEN_KEY = 'st_token';
  var LANG_KEY = 'st_lang';
  var QUEUE_KEY = 'sg_location_queue';
  var PAGE = document.documentElement.getAttribute('data-page') || 'safety';
  var LANG = 'en';
  try { LANG = localStorage.getItem(LANG_KEY) === 'ar' ? 'ar' : 'en'; } catch (e) {}

  var DICT = {
    'SafeGuard 360': ['SafeGuard 360', 'سيف جارد 360'],
    'Tourist safety': ['Tourist safety', 'أمان السايح'],
    'Your safety centre': ['Your safety centre', 'مركز الأمان بتاعك'],
    'Start a safety session, share your location only while you choose to, and ask our support team for help.': [
      'Start a safety session, share your location only while you choose to, and ask our support team for help.',
      'ابدأ جلسة أمان، شارك موقعك بس وقت ما تختار، واطلب مساعدة فريق الدعم بتاعنا.'],
    'Phase 1 - platform support only': ['Phase 1 - platform support only', 'المرحلة الأولى - دعم المنصة بس'],
    'Phase 1: our own support team handles every request. The platform is not connected to the police, the tourist police, an ambulance service or any government body, and it never sends anything to them.': [
      'Phase 1: our own support team handles every request. The platform is not connected to the police, the tourist police, an ambulance service or any government body, and it never sends anything to them.',
      'المرحلة الأولى: فريق الدعم بتاعنا هو اللي بيتعامل مع كل طلب. المنصة مش متصلة بالشرطة ولا شرطة السياحة ولا الإسعاف ولا أي جهة حكومية، ومبتبعتلهمش أي حاجة.'],
    'If you are in immediate danger, call the local emergency services now: police 122, ambulance 123, tourist police 126, fire 180. Then tell us here so our team can follow up.': [
      'If you are in immediate danger, call the local emergency services now: police 122, ambulance 123, tourist police 126, fire 180. Then tell us here so our team can follow up.',
      'لو انت في خطر فوري اتصل بخدمات الطوارئ المحلية حالًا: الشرطة 122، الإسعاف 123، شرطة السياحة 126، المطافئ 180. وبعدين بلّغنا هنا عشان فريقنا يتابع.'],
    'Safety session': ['Safety session', 'جلسة الأمان'],
    'Location permission': ['Location permission', 'إذن الموقع'],
    'Location sharing': ['Location sharing', 'مشاركة الموقع'],
    'Last location update': ['Last location update', 'آخر تحديث للموقع'],
    'Next check-in': ['Next check-in', 'التشيك-إن الجاي'],
    'Trusted contacts': ['Trusted contacts', 'جهات اتصال موثوقة'],
    'Open requests': ['Open requests', 'طلبات مفتوحة'],
    'Connection': ['Connection', 'الاتصال'],
    'Active': ['Active', 'شغالة'],
    'Paused': ['Paused', 'متوقفة مؤقتًا'],
    'Ended': ['Ended', 'خلصت'],
    'None yet': ['None yet', 'مفيش لسه'],
    'Not requested': ['Not requested', 'مطلوبش'],
    'Granted': ['Granted', 'تم السماح'],
    'Denied': ['Denied', 'مرفوض'],
    'Unavailable': ['Unavailable', 'مش متاح'],
    'Not supported by this browser': ['Not supported by this browser', 'المتصفح ده مش بيدعمها'],
    'On': ['On', 'شغالة'],
    'Off': ['Off', 'مقفولة'],
    'Unknown': ['Unknown', 'مش معروف'],
    'No location received yet': ['No location received yet', 'مفيش موقع وصل لسه'],
    'Stale - current location unavailable': ['Stale - current location unavailable', 'قديم - الموقع الحالي مش متاح'],
    'Online': ['Online', 'متصل'],
    'Offline - updates are queued': ['Offline - updates are queued', 'غير متصل - التحديثات في الانتظار'],
    'Start safety session': ['Start safety session', 'ابدأ جلسة أمان'],
    'Pause sharing': ['Pause sharing', 'وقّف المشاركة'],
    'Resume sharing': ['Resume sharing', 'كمّل المشاركة'],
    'End session': ['End session', 'أنهِ الجلسة'],
    "I'm safe": ["I'm safe", 'أنا بخير'],
    'Confirm check-in': ['Confirm check-in', 'أكد التشيك-إن'],
    'Before you start': ['Before you start', 'قبل ما تبدأ'],
    'What is collected: your coordinates, the accuracy your device reports, and the time of each update - only while the session is active and sharing is on.': [
      'What is collected: your coordinates, the accuracy your device reports, and the time of each update - only while the session is active and sharing is on.',
      'اللي بيتسجل: إحداثياتك، ودقة الموقع اللي جهازك بيقولها، ووقت كل تحديث - بس وقت ما الجلسة شغالة والمشاركة مفتوحة.'],
    'Who sees it: you, and safety staff handling a case you opened and authorized. Every staff read is written to an access log.': [
      'Who sees it: you, and safety staff handling a case you opened and authorized. Every staff read is written to an access log.',
      'مين بيشوفه: انت، وفريق الأمان اللي بيتعامل مع حالة انت فتحتها وسمحت بيها. كل قراءة من الفريق بتتسجل في سجل.'],
    'How long: 24 hours for location points, then they are deleted automatically.': [
      'How long: 24 hours for location points, then they are deleted automatically.',
      'مدة الاحتفاظ: 24 ساعة لنقاط الموقع وبعدها بتتمسح تلقائيًا.'],
    'Stopping: pause or end the session at any time, or turn sharing off. You can also delete your history now.': [
      'Stopping: pause or end the session at any time, or turn sharing off. You can also delete your history now.',
      'الإيقاف: تقدر توقف أو تنهي الجلسة في أي وقت، أو تقفل المشاركة. وتقدر كمان تمسح تاريخ موقعك حالًا.'],
    'Background updates are limited by the browser and the phone: with the tab closed, the screen locked or the app in the background, updates can pause. A website cannot promise continuous background tracking.': [
      'Background updates are limited by the browser and the phone: with the tab closed, the screen locked or the app in the background, updates can pause. A website cannot promise continuous background tracking.',
      'التحديثات في الخلفية محدودة بالمتصفح والموبايل: لو التاب اتقفل أو الشاشة اتقفلت أو التطبيق في الخلفية، التحديثات ممكن تتوقف. مفيش موقع يقدر يوعد بتتبع مستمر في الخلفية.'],
    'I understand, start the session': ['I understand, start the session', 'فاهم، ابدأ الجلسة'],
    'Cancel': ['Cancel', 'إلغاء'],
    'Check-in schedule': ['Check-in schedule', 'جدول التشيك-إن'],
    'Every': ['Every', 'كل'],
    'hour': ['hour', 'ساعة'],
    'hours': ['hours', 'ساعات'],
    'Grace period after a missed check-in': ['Grace period after a missed check-in', 'فترة السماح بعد تشيك-إن فايت'],
    'minutes': ['minutes', 'دقيقة'],
    'Session length': ['Session length', 'مدة الجلسة'],
    'Escalate to support if a check-in is missed': ['Escalate to support if a check-in is missed', 'تصعيد للدعم لو التشيك-إن فات'],
    'Save schedule': ['Save schedule', 'احفظ الجدول'],
    'Saved.': ['Saved.', 'اتحفظ.'],
    'Check-in due': ['Check-in due', 'التشيك-إن مستحق'],
    'A missed check-in is not proof that something happened to you. It only tells our team to check in.': [
      'A missed check-in is not proof that something happened to you. It only tells our team to check in.',
      'التشيك-إن الفايت مش دليل إن حصل حاجة. هو بس بيقول لفريقنا يتواصل.'],
    'Your location': ['Your location', 'موقعك'],
    'Enable location': ['Enable location', 'اسمح بالموقع'],
    'Location is only read while a session is active and sharing is on.': [
      'Location is only read while a session is active and sharing is on.',
      'الموقع بيتقرأ بس وقت ما الجلسة شغالة والمشاركة مفتوحة.'],
    'Queued updates': ['Queued updates', 'تحديثات في الانتظار'],
    'Last 24 hours': ['Last 24 hours', 'آخر 24 ساعة'],
    'Points recorded': ['Points recorded', 'نقاط متسجلة'],
    'Gaps in the route': ['Gaps in the route', 'فجوات في المسار'],
    'No gaps recorded.': ['No gaps recorded.', 'مفيش فجوات متسجلة.'],
    'The map draws only the points that were actually recorded. Nothing is filled in between them.': [
      'The map draws only the points that were actually recorded. Nothing is filled in between them.',
      'الخريطة بترسم بس النقاط اللي اتسجلت فعلًا. مفيش أي حاجة بتتحط بينهم.'],
    'Ask for help': ['Ask for help', 'اطلب مساعدة'],
    'What do you need?': ['What do you need?', 'محتاج إيه؟'],
    'Describe the problem': ['Describe the problem', 'اوصف المشكلة'],
    'Share my latest location with the support team': ['Share my latest location with the support team', 'شارك آخر موقع مع فريق الدعم'],
    'Share my 24-hour location history with the support team': ['Share my 24-hour location history with the support team', 'شارك تاريخ موقعي 24 ساعة مع فريق الدعم'],
    'Send request': ['Send request', 'ابعت الطلب'],
    'Your request is open': ['Your request is open', 'طلبك مفتوح'],
    'Case reference': ['Case reference', 'رقم الحالة'],
    'Track it': ['Track it', 'تابعها'],
    'Emergency - immediate danger': ['Emergency - immediate danger', 'طوارئ - خطر فوري'],
    'My requests': ['My requests', 'طلباتي'],
    'No requests yet.': ['No requests yet.', 'مفيش طلبات لسه.'],
    'Add a trusted contact': ['Add a trusted contact', 'ضيف جهة اتصال موثوقة'],
    'Name': ['Name', 'الاسم'],
    'Email': ['Email', 'الإيميل'],
    'Phone': ['Phone', 'الموبايل'],
    'Nothing is shared with a contact until they confirm by email.': [
      'Nothing is shared with a contact until they confirm by email.',
      'مفيش أي حاجة بتتشارك مع جهة الاتصال قبل ما تأكد على الإيميل.'],
    'Add': ['Add', 'ضيف'],
    'Remove': ['Remove', 'شيل'],
    'Pending verification': ['Pending verification', 'مستنية التأكيد'],
    'Verified': ['Verified', 'متأكدة'],
    'Channel unavailable': ['Channel unavailable', 'القناة مش متاحة'],
    'Revoked': ['Revoked', 'ملغية'],
    'Your data': ['Your data', 'بياناتك'],
    'Delete my location history now': ['Delete my location history now', 'امسح تاريخ موقعي حالًا'],
    'Deleted': ['Deleted', 'اتمسح'],
    'Sign in to use SafeGuard 360': ['Sign in to use SafeGuard 360', 'سجل دخول لاستخدام سيف جارد 360'],
    'Sign in': ['Sign in', 'دخول'],
    'Something went wrong. Try again.': ['Something went wrong. Try again.', 'حصلت مشكلة. جرب تاني.'],
    'Session started.': ['Session started.', 'الجلسة بدأت.'],
    'Sharing paused.': ['Sharing paused.', 'المشاركة اتوقفت.'],
    'Sharing resumed.': ['Sharing resumed.', 'المشاركة رجعت.'],
    'Session ended. Location collection stopped.': ['Session ended. Location collection stopped.', 'الجلسة خلصت. تسجيل الموقع وقف.'],
    'End this session? Location collection stops immediately.': ['End this session? Location collection stops immediately.', 'تنهي الجلسة؟ تسجيل الموقع هيقف حالًا.'],
    'Confirm': ['Confirm', 'تأكيد'],
    'Loading...': ['Loading...', 'جاري التحميل...'],
    'Case': ['Case', 'الحالة'],
    'Status': ['Status', 'الحالة'],
    'Priority': ['Priority', 'الأولوية'],
    'Opened': ['Opened', 'اتفتحت'],
    'Messages': ['Messages', 'الرسائل'],
    'Write a message': ['Write a message', 'اكتب رسالة'],
    'Send': ['Send', 'ابعت'],
    'Timeline': ['Timeline', 'الخط الزمني'],
    'Close request': ['Close request', 'اقفل الطلب'],
    'Support': ['Support', 'الدعم'],
    'You': ['You', 'انت'],
    'Safety Operations Center': ['Safety Operations Center', 'مركز عمليات الأمان'],
    'Open cases': ['Open cases', 'حالات مفتوحة'],
    'Emergencies': ['Emergencies', 'طوارئ'],
    'New': ['New', 'جديدة'],
    'Missed check-ins': ['Missed check-ins', 'تشيك-إن فايت'],
    'Awaiting tourist': ['Awaiting tourist', 'مستنية السايح'],
    'Assigned to me': ['Assigned to me', 'مسندة ليا'],
    'Resolved in 24h': ['Resolved in 24h', 'اتحلت في 24 ساعة'],
    'Assign to me': ['Assign to me', 'سندها ليا'],
    'Internal notes (never shown to the tourist)': ['Internal notes (never shown to the tourist)', 'ملاحظات داخلية (متظهرش للسايح أبدًا)'],
    'Add note': ['Add note', 'ضيف ملاحظة'],
    'Authorized location': ['Authorized location', 'الموقع المسموح بيه'],
    'The tourist did not authorize location for this case.': ['The tourist did not authorize location for this case.', 'السايح مأذنش بالموقع في الحالة دي.'],
    'Check-ins': ['Check-ins', 'التشيك-إن'],
    'Summary': ['Summary', 'ملخص'],
    'Case summary': ['Case summary', 'ملخص الحالة'],
    'Rule-based summary, built from the case rows only.': ['Rule-based summary, built from the case rows only.', 'ملخص بالقواعد، مبني على بيانات الحالة بس.'],
    'No case selected': ['No case selected', 'مفيش حالة مختارة'],
    'Select a case from the list.': ['Select a case from the list.', 'اختار حالة من القايمة.'],
    'Not authorized': ['Not authorized', 'مش مسموح'],
    'Staff only.': ['Staff only.', 'للفريق بس.'],
    'Filter': ['Filter', 'فلتر'],
    'All': ['All', 'الكل'],
    'Access log': ['Access log', 'سجل الوصول'],
    'Safety staff roles': ['Safety staff roles', 'أدوار فريق الأمان'],
    'Agent': ['Agent', 'موظف دعم'],
    'Manager': ['Manager', 'مدير أمان'],
    'Update': ['Update', 'تحديث'],
    'ok': ['ok', 'تم']
  };

  function t(key) {
    var pair = DICT[key];
    if (!pair) return key;
    return LANG === 'ar' ? pair[1] : pair[0];
  }

  function el(tag, cls, html) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (html != null) node.innerHTML = html;
    return node;
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function token() {
    try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  }

  function fmtDate(iso) {
    if (!iso) return '-';
    var date = new Date(iso);
    if (isNaN(date.getTime())) return '-';
    try {
      return new Intl.DateTimeFormat(LANG === 'ar' ? 'ar-EG' : 'en-GB', {
        day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
        hour12: false
      }).format(date);
    } catch (e) { return date.toISOString().slice(0, 16).replace('T', ' '); }
  }

  function fmtTime(iso) {
    if (!iso) return '-';
    var date = new Date(iso);
    if (isNaN(date.getTime())) return '-';
    try {
      return new Intl.DateTimeFormat(LANG === 'ar' ? 'ar-EG' : 'en-GB', {
        hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
      }).format(date);
    } catch (e) { return date.toISOString().slice(11, 19); }
  }

  function api(path, options) {
    var opt = options || {};
    var headers = new Headers(opt.headers || {});
    headers.set('Content-Type', 'application/json');
    var bearer = token();
    if (bearer) headers.set('Authorization', 'Bearer ' + bearer);
    return fetch(API + path, {
      method: opt.method || 'GET',
      headers: headers,
      credentials: 'include',
      body: opt.body ? JSON.stringify(opt.body) : undefined
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        return { ok: response.ok, status: response.status, data: data };
      });
    });
  }

  function flash(node, message, kind) {
    if (!node) return;
    node.className = 'flash show ' + (kind || 'info');
    node.textContent = message;
  }

  function needSignIn(mount) {
    mount.innerHTML = '';
    var box = el('div', 'card');
    box.appendChild(el('h2', null, t('Sign in to use SafeGuard 360')));
    var a = el('a', 'btn', t('Sign in'));
    a.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
    a.style.display = 'inline-block';
    a.style.marginTop = '14px';
    a.style.textDecoration = 'none';
    box.appendChild(a);
    mount.appendChild(box);
  }

  // ---------------------------------------------------------------- offline queue
  function readQueue() {
    try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]'); } catch (e) { return []; }
  }
  function writeQueue(rows) {
    try { localStorage.setItem(QUEUE_KEY, JSON.stringify(rows.slice(-500))); } catch (e) {}
  }
  function queuePoint(point) {
    var rows = readQueue();
    rows.push(point);
    writeQueue(rows);
  }

  var SG = {
    api: api, t: t, el: el, esc: esc, fmtDate: fmtDate, fmtTime: fmtTime,
    flash: flash, token: token, needSignIn: needSignIn, LANG: LANG,
    readQueue: readQueue, writeQueue: writeQueue, queuePoint: queuePoint,
    API: API
  };
  window.SG = SG;

  // ---------------------------------------------------------------- shared ui
  function translate(root) {
    var nodes = (root || document).querySelectorAll('[data-i18n]');
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].textContent = t(nodes[i].getAttribute('data-i18n'));
    }
    document.documentElement.lang = LANG;
    document.documentElement.dir = LANG === 'ar' ? 'rtl' : 'ltr';
    document.title = (PAGE === 'ops' ? t('Safety Operations Center')
      : PAGE === 'case' ? t('Case') : 'SafeGuard 360') + ' | Smart Traveller AI';
  }

  function setText(id, value, cls) {
    var node = document.getElementById(id);
    if (!node) return;
    node.textContent = value == null ? '-' : value;
    if (cls) node.className = 'v ' + cls;
  }

  function tile(key, value, note, cls) {
    var box = el('div', 'tile');
    box.appendChild(el('div', 'k', esc(t(key))));
    var v = el('div', 'v' + (cls ? ' ' + cls : ''), esc(value == null ? '-' : value));
    if (note) v.appendChild(el('small', null, esc(note)));
    box.appendChild(v);
    return box;
  }

  // ================================================================ SAFETY PAGE
  var geo = { watch: null, state: 'unknown', last: null };
  var leafletPromise = null;

  function loadLeaflet() {
    if (window.L) return Promise.resolve(window.L);
    if (leafletPromise) return leafletPromise;
    leafletPromise = new Promise(function (resolve, reject) {
      var css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = 'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css';
      document.head.appendChild(css);
      var script = document.createElement('script');
      script.src = 'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js';
      script.onload = function () { resolve(window.L); };
      script.onerror = function () { reject(new Error('leaflet')); };
      document.head.appendChild(script);
    });
    return leafletPromise;
  }

  function drawMap(nodeId, points, options) {
    var node = document.getElementById(nodeId);
    if (!node || !points || !points.length) return;
    loadLeaflet().then(function (L) {
      var map = L.map(nodeId, { zoomControl: true, attributionControl: true });
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap'
      }).addTo(map);
      var latlngs = points.map(function (p) { return [p.lat, p.lng]; });
      if (latlngs.length > 1 && (!options || options.line !== false)) {
        L.polyline(latlngs, { color: '#d4af37', weight: 3, opacity: .9 }).addTo(map);
      }
      latlngs.forEach(function (ll, index) {
        var first = index === 0, last = index === latlngs.length - 1;
        L.circleMarker(ll, {
          radius: first || last ? 7 : 4,
          color: first ? '#34d399' : last ? '#f87171' : '#f3e5ab',
          fillColor: first ? '#34d399' : last ? '#f87171' : '#d4af37',
          fillOpacity: .95, weight: 2
        }).addTo(map).bindPopup(fmtDate(points[index].recorded_at));
      });
      map.fitBounds(L.latLngBounds(latlngs).pad(0.25));
      setTimeout(function () { map.invalidateSize(); }, 250);
    }).catch(function () {
      node.innerHTML = '<p class="hint" style="padding:14px">' +
        esc(LANG === 'ar' ? 'الخريطة مش متاحة دلوقتي. النقاط والوقت موجودين في القايمة.' :
          'The map could not load. The points and times are in the list.') + '</p>';
    });
  }

  function geoStateLabel() {
    if (!navigator.geolocation) return t('Not supported by this browser');
    if (geo.state === 'granted') return t('Granted');
    if (geo.state === 'denied') return t('Denied');
    if (geo.state === 'unavailable') return t('Unavailable');
    return t('Not requested');
  }

  function flushQueue(sessionId) {
    var rows = readQueue();
    if (!rows.length || !sessionId) return Promise.resolve();
    var batch = rows.slice(0, 60);
    return api('/api/safety/locations', {
      method: 'POST', body: { points: batch }
    }).then(function (result) {
      if (result.ok) {
        writeQueue(readQueue().slice(batch.length));
        updateQueuePill();
      }
      return result;
    }).catch(function () { return null; });
  }

  function updateQueuePill() {
    var pill = document.getElementById('sg-queue-pill');
    if (!pill) return;
    var count = readQueue().length;
    pill.textContent = t('Queued updates') + ': ' + count;
    pill.className = 'pill' + (count ? ' high' : '');
  }

  function startWatch(session) {
    if (!navigator.geolocation) { geo.state = 'unavailable'; return; }
    if (geo.watch !== null) return;
    geo.watch = navigator.geolocation.watchPosition(function (position) {
      geo.state = 'granted';
      geo.last = position;
      var point = {
        client_event_id: 'p' + position.timestamp + '-' + Math.random().toString(36).slice(2, 8),
        lat: position.coords.latitude,
        lng: position.coords.longitude,
        accuracy: position.coords.accuracy,
        recorded_at: new Date(position.timestamp || Date.now()).toISOString(),
        source: 'device'
      };
      queuePoint(point);
      updateQueuePill();
      flushQueue(session && session.id);
    }, function (error) {
      geo.state = error && error.code === 1 ? 'denied' : 'unavailable';
      var node = document.getElementById('sg-geo-state');
      if (node) node.textContent = geoStateLabel();
    }, { enableHighAccuracy: true, maximumAge: 15000, timeout: 25000 });
  }

  function stopWatch() {
    if (geo.watch !== null && navigator.geolocation) {
      navigator.geolocation.clearWatch(geo.watch);
      geo.watch = null;
    }
  }

  function renderSessionActions(session) {
    var box = document.getElementById('sg-session-actions');
    if (!box) return;
    box.innerHTML = '';
    if (!session || session.status === 'ended') {
      var start = el('button', 'btn', t('Start safety session'));
      start.onclick = openStartDialog;
      box.appendChild(start);
      return;
    }
    if (session.status === 'active') {
      var pause = el('button', 'btn ghost', t('Pause sharing'));
      pause.onclick = function () {
        api('/api/safety/session/pause', { method: 'POST', body: {} }).then(function (r) {
          if (r.ok) { flash(document.getElementById('sg-flash'), t('Sharing paused.'), 'ok'); stopWatch(); loadOverview(); }
          else flash(document.getElementById('sg-flash'), r.data.message || t('Something went wrong. Try again.'), 'err');
        });
      };
      box.appendChild(pause);
    } else if (session.status === 'paused') {
      var resume = el('button', 'btn ghost', t('Resume sharing'));
      resume.onclick = function () {
        api('/api/safety/session/resume', { method: 'POST', body: {} }).then(function (r) {
          if (r.ok) { flash(document.getElementById('sg-flash'), t('Sharing resumed.'), 'ok'); loadOverview(); }
          else flash(document.getElementById('sg-flash'), r.data.message || t('Something went wrong. Try again.'), 'err');
        });
      };
      box.appendChild(resume);
    }
    var end = el('button', 'btn danger', t('End session'));
    end.onclick = function () {
      if (!window.confirm(t('End this session? Location collection stops immediately.'))) return;
      api('/api/safety/session/end', { method: 'POST', body: { confirm: 'end' } }).then(function (r) {
        if (r.ok) {
          stopWatch();
          flash(document.getElementById('sg-flash'), t('Session ended. Location collection stopped.'), 'ok');
          loadOverview();
        } else {
          flash(document.getElementById('sg-flash'), r.data.message || t('Something went wrong. Try again.'), 'err');
        }
      });
    };
    box.appendChild(end);
  }

  function openStartDialog() {
    var dialog = document.getElementById('sg-start-dialog');
    if (dialog) { dialog.remove(); }
    dialog = el('div');
    dialog.id = 'sg-start-dialog';
    dialog.style.cssText = 'position:fixed;inset:0;background:rgba(3,7,18,.78);z-index:99999;display:flex;align-items:center;justify-content:center;padding:18px';
    var card = el('div', 'card');
    card.style.cssText = 'max-width:560px;max-height:88vh;overflow:auto';
    card.appendChild(el('h2', null, esc(t('Before you start'))));
    ['What is collected: your coordinates, the accuracy your device reports, and the time of each update - only while the session is active and sharing is on.',
      'Who sees it: you, and safety staff handling a case you opened and authorized. Every staff read is written to an access log.',
      'How long: 24 hours for location points, then they are deleted automatically.',
      'Stopping: pause or end the session at any time, or turn sharing off. You can also delete your history now.',
      'Background updates are limited by the browser and the phone: with the tab closed, the screen locked or the app in the background, updates can pause. A website cannot promise continuous background tracking.'
    ].forEach(function (line) {
      var p = el('p', 'hint', esc(t(line)));
      p.style.fontSize = '13px';
      card.appendChild(p);
    });
    var row = el('div', 'row');
    row.style.marginTop = '16px';
    var go = el('button', 'btn', t('I understand, start the session'));
    go.onclick = function () {
      api('/api/safety/session/start', {
        method: 'POST',
        body: { consent_location: true, checkin_interval_min: 1, grace_minutes: 30, duration_hours: 8, escalation_enabled: true }
      }).then(function (r) {
        dialog.remove();
        if (r.ok) {
          flash(document.getElementById('sg-flash'), t('Session started.'), 'ok');
          requestGeoAndStart(r.data.session);
          loadOverview();
        } else {
          flash(document.getElementById('sg-flash'), r.data.message || t('Something went wrong. Try again.'), 'err');
        }
      });
    };
    var cancel = el('button', 'btn plain', t('Cancel'));
    cancel.onclick = function () { dialog.remove(); };
    row.appendChild(go);
    row.appendChild(cancel);
    card.appendChild(row);
    dialog.appendChild(card);
    document.body.appendChild(dialog);
  }

  function requestGeoAndStart(session) {
    if (!navigator.geolocation) { geo.state = 'unavailable'; return; }
    navigator.geolocation.getCurrentPosition(function () {
      geo.state = 'granted';
      startWatch(session);
      flushQueue(session.id);
    }, function (error) {
      geo.state = error && error.code === 1 ? 'denied' : 'unavailable';
      var node = document.getElementById('sg-geo-state');
      if (node) node.textContent = geoStateLabel();
    }, { enableHighAccuracy: true, timeout: 20000 });
  }

  function renderTiles(overview) {
    var box = document.getElementById('sg-tiles');
    if (!box) return;
    box.innerHTML = '';
    var session = overview.session;
    var loc = overview.location || {};
    box.appendChild(tile('Safety session',
      session ? t(session.status === 'active' ? 'Active' : session.status === 'paused' ? 'Paused' : 'Ended') : t('None yet'),
      session ? t('Opened') + ' ' + fmtDate(session.started_at) : null,
      session && session.status === 'active' ? 'gold' : ''));
    box.appendChild(tile('Location permission', geoStateLabel()));
    box.appendChild(tile('Location sharing',
      session ? t(loc.sharing ? 'On' : 'Off') : t('Off'),
      null, loc.sharing ? 'gold' : 'warn'));
    box.appendChild(tile('Last location update',
      loc.last_update_at ? fmtDate(loc.last_update_at) : t('No location received yet'),
      loc.stale ? t('Stale - current location unavailable') : null,
      loc.stale ? 'warn' : ''));
    // The schedule is on the session; a check-in row only exists once one is
    // due. Showing "None yet" while a check-in is scheduled would be wrong.
    var nextCheckin = (overview.checkin && overview.checkin.due_at)
      || (session && session.next_checkin_at) || null;
    box.appendChild(tile('Next check-in', nextCheckin ? fmtDate(nextCheckin) : t('None yet'),
      overview.checkin ? overview.checkin.status : null));
    box.appendChild(tile('Trusted contacts',
      (overview.trusted_contacts.total || 0) + ' / ' + (overview.trusted_contacts.verified || 0),
      t('Verified')));
    box.appendChild(tile('Open requests', String(overview.open_cases || 0)));
    box.appendChild(tile('Connection', navigator.onLine ? t('Online') : t('Offline - updates are queued'),
      null, navigator.onLine ? '' : 'warn'));
    var stamp = document.getElementById('sg-server-time');
    if (stamp) stamp.textContent = fmtTime(overview.server_time);
  }

  function renderCheckin(overview) {
    var card = document.getElementById('sg-checkin-card');
    if (!card) return;
    card.innerHTML = '';
    var checkin = overview.checkin;
    var session = overview.session;
    if (!session || session.status === 'ended') {
      card.appendChild(el('p', 'empty', esc(t('None yet'))));
      return;
    }
    if (!checkin) {
      card.appendChild(el('p', 'empty', esc(session && session.next_checkin_at
        ? t('Next check-in') + ': ' + fmtDate(session.next_checkin_at)
        : t('None yet'))));
      return;
    }
    var label = { pending: 'Check-in due', reminded: 'Check-in due', confirmed: 'Confirmed',
      missed: 'Check-in due', cancelled: 'Ended' }[checkin.status] || checkin.status;
    card.appendChild(el('h3', null, esc(t(label))));
    card.appendChild(el('p', 'hint', esc(t('Next check-in') + ': ' + fmtDate(checkin.due_at))));
    if (checkin.status === 'pending' || checkin.status === 'reminded') {
      var ok = el('button', 'btn', t("I'm safe"));
      ok.onclick = function () {
        api('/api/safety/checkins/confirm', { method: 'POST', body: { checkin_id: checkin.id } })
          .then(function (r) {
            if (r.ok) { flash(document.getElementById('sg-flash'), t('Saved.'), 'ok'); loadOverview(); }
            else flash(document.getElementById('sg-flash'), r.data.message || t('Something went wrong. Try again.'), 'err');
          });
      };
      card.appendChild(ok);
    }
    if (checkin.case_ref) {
      var link = el('a', 'btn ghost small', esc(t('Track it')));
      link.href = '/safety-case.html?ref=' + encodeURIComponent(checkin.case_ref);
      link.style.textDecoration = 'none';
      link.style.marginInlineStart = '8px';
      card.appendChild(link);
    }
    card.appendChild(el('p', 'hint', esc(t('A missed check-in is not proof that something happened to you. It only tells our team to check in.'))));
  }

  function fillSchedule(config, session) {
    var interval = document.getElementById('sg-interval');
    var grace = document.getElementById('sg-grace');
    var duration = document.getElementById('sg-duration');
    if (interval && !interval.options.length) {
      (config.intervals || [1, 2, 3, 4]).forEach(function (value) {
        var opt = el('option', null, value + ' ' + t(value === 1 ? 'hour' : 'hours'));
        opt.value = String(value * 60);
        interval.appendChild(opt);
      });
    }
    if (grace && !grace.options.length) {
      (config.grace_options || [15, 30, 60]).forEach(function (value) {
        var opt = el('option', null, value + ' ' + t('minutes'));
        opt.value = String(value);
        grace.appendChild(opt);
      });
    }
    if (duration && !duration.options.length) {
      (config.durations || [4, 8, 12, 24]).forEach(function (value) {
        var opt = el('option', null, value + ' ' + t('hours'));
        opt.value = String(value);
        duration.appendChild(opt);
      });
    }
    if (session) {
      if (interval) interval.value = String(session.checkin_interval_min || 60);
      if (grace) grace.value = String(session.grace_minutes || 30);
      if (duration) duration.value = String(session.duration_hours || 8);
      var esc0 = document.getElementById('sg-escalate');
      if (esc0) esc0.checked = !!session.escalation_enabled;
    }
  }

  function loadOverview() {
    var mount = document.getElementById('sg-mount');
    api('/api/safety/overview').then(function (result) {
      if (result.status === 401) { needSignIn(mount); return; }
      if (!result.ok) { flash(document.getElementById('sg-flash'), result.data.message || t('Something went wrong. Try again.'), 'err'); return; }
      var overview = result.data;
      mount.innerHTML = '';
      ['sg-overview-sec', 'sg-checkin-sec', 'sg-location-sec', 'sg-history-sec', 'sg-help-sec',
        'sg-contacts-sec', 'sg-data-sec'].forEach(function (id) {
        var node = document.getElementById(id);
        if (node) node.hidden = false;
      });
      renderTiles(overview);
      renderSessionActions(overview.session);
      renderCheckin(overview);
      api('/api/safety/config').then(function (cfg) {
        if (cfg.ok) fillSchedule(cfg.data, overview.session);
      });
      var stateNode = document.getElementById('sg-geo-state');
      if (stateNode) stateNode.textContent = geoStateLabel();
      updateQueuePill();
      if (overview.session && overview.session.status === 'active') {
        if (!navigator.geolocation) geo.state = 'unavailable';
        else if (geo.state === 'unknown') {
          navigator.permissions && navigator.permissions.query
            ? navigator.permissions.query({ name: 'geolocation' }).then(function (p) {
                geo.state = p.state === 'granted' ? 'granted' : p.state === 'denied' ? 'denied' : 'unknown';
                if (stateNode) stateNode.textContent = geoStateLabel();
                if (p.state === 'granted') startWatch(overview.session);
              }).catch(function () {})
            : startWatch(overview.session);
        } else if (geo.state === 'granted') {
          startWatch(overview.session);
        }
      } else {
        stopWatch();
      }
      loadHistory();
      loadCases();
      loadContacts();
      loadPolicy();
    }).catch(function () {
      flash(document.getElementById('sg-flash'), t('Something went wrong. Try again.'), 'err');
    });
  }

  function loadHistory() {
    api('/api/safety/locations').then(function (result) {
      if (!result.ok) return;
      var data = result.data;
      var meta = document.getElementById('sg-history-meta');
      if (meta) meta.textContent = t('Points recorded') + ': ' + data.count;
      var timeline = document.getElementById('sg-timeline');
      if (timeline) {
        timeline.innerHTML = '';
        if (!data.points.length) {
          timeline.appendChild(el('p', 'empty', esc(t('No location received yet'))));
        } else {
          data.points.slice().reverse().forEach(function (point) {
            var row = el('div', 'tl');
            row.appendChild(el('b', null, esc(fmtTime(point.recorded_at))));
            row.appendChild(el('span', null, esc(point.lat.toFixed(5) + ', ' + point.lng.toFixed(5)
              + (point.accuracy ? ' · ±' + Math.round(point.accuracy) + 'm' : ''))));
            timeline.appendChild(row);
          });
        }
      }
      var gaps = document.getElementById('sg-gaps');
      if (gaps) {
        gaps.innerHTML = '';
        if (!data.gaps.length) gaps.appendChild(el('p', 'empty', esc(t('No gaps recorded.'))));
        data.gaps.forEach(function (gap) {
          gaps.appendChild(el('div', 'item', '<div class="m">' + esc(fmtDate(gap.from) + ' → ' + fmtDate(gap.to)
            + ' · ' + gap.minutes + ' ' + t('minutes')) + '</div>'));
        });
      }
      drawMap('sg-map', data.points);
    });
  }

  function fillTypes(config) {
    var select = document.getElementById('sg-type');
    if (!select || select.options.length) return;
    var types = config.request_types || {};
    Object.keys(types).forEach(function (key) {
      if (key === 'emergency') return;
      var opt = el('option', null, esc(types[key]));
      opt.value = key;
      select.appendChild(opt);
    });
    var emergency = el('option', null, esc(t('Emergency - immediate danger')));
    emergency.value = 'emergency';
    select.insertBefore(emergency, select.firstChild);
  }

  function sendRequest() {
    var type = document.getElementById('sg-type').value;
    var description = document.getElementById('sg-desc').value.trim();
    var resultBox = document.getElementById('sg-request-result');
    if (description.length < 3) {
      flash(resultBox, LANG === 'ar' ? 'اكتب باختصار إيه اللي حصل.' : 'Tell us briefly what happened.', 'err');
      return;
    }
    var button = document.getElementById('sg-send-request');
    button.disabled = true;
    api('/api/safety/cases', {
      method: 'POST',
      body: {
        type: type,
        description: description,
        share_latest_location: document.getElementById('sg-share-latest').checked,
        share_history: document.getElementById('sg-share-history').checked
      }
    }).then(function (r) {
      button.disabled = false;
      if (!r.ok) { flash(resultBox, r.data.message || t('Something went wrong. Try again.'), 'err'); return; }
      var data = r.data;
      resultBox.innerHTML = '';
      var box = el('div', 'item');
      box.appendChild(el('div', 't', esc(t('Your request is open'))));
      box.appendChild(el('div', 'm', esc(t('Case reference') + ': ' + data.case.ref)));
      if (data.emergency) {
        var warn = el('div', 'notice');
        warn.style.marginTop = '10px';
        warn.textContent = LANG === 'ar' ? data.emergency_notice_ar : data.emergency_notice;
        box.appendChild(warn);
      }
      var link = el('a', 'btn small', esc(t('Track it')));
      link.href = '/safety-case.html?ref=' + encodeURIComponent(data.case.ref);
      link.style.textDecoration = 'none';
      link.style.display = 'inline-block';
      link.style.marginTop = '10px';
      box.appendChild(link);
      resultBox.appendChild(box);
      document.getElementById('sg-desc').value = '';
      loadCases();
    });
  }

  function loadCases() {
    api('/api/safety/cases').then(function (result) {
      if (!result.ok) return;
      var box = document.getElementById('sg-cases');
      if (!box) return;
      box.innerHTML = '';
      if (!result.data.cases.length) {
        box.appendChild(el('p', 'empty', esc(t('No requests yet.'))));
        return;
      }
      result.data.cases.forEach(function (row) {
        var item = el('div', 'item');
        var top = el('div', 'top');
        var left = el('div');
        left.appendChild(el('div', 't', esc(row.type_label)));
        left.appendChild(el('div', 'm', esc(row.ref + ' · ' + fmtDate(row.created_at))));
        top.appendChild(left);
        var pill = el('span', 'pill ' + (row.priority === 'emergency' ? 'emergency' : row.priority === 'high' ? 'high' : ''),
          esc(row.status.replace(/_/g, ' ')));
        top.appendChild(pill);
        item.appendChild(top);
        var link = el('a', 'btn ghost small', esc(t('Track it')));
        link.href = '/safety-case.html?ref=' + encodeURIComponent(row.ref);
        link.style.textDecoration = 'none';
        link.style.marginTop = '10px';
        link.style.display = 'inline-block';
        item.appendChild(link);
        box.appendChild(item);
      });
    });
  }

  function loadContacts() {
    api('/api/safety/contacts').then(function (result) {
      if (!result.ok) return;
      var box = document.getElementById('sg-contacts');
      if (!box) return;
      box.innerHTML = '';
      if (!result.data.contacts.length) {
        box.appendChild(el('p', 'empty', esc(t('No requests yet.'))));
      }
      result.data.contacts.forEach(function (row) {
        var item = el('div', 'item');
        var top = el('div', 'top');
        var left = el('div');
        left.appendChild(el('div', 't', esc(row.name)));
        left.appendChild(el('div', 'm', esc(row.channel + ' · ' + row.value)));
        top.appendChild(left);
        top.appendChild(el('span', 'pill', esc(t({
          verified: 'Verified', pending_verification: 'Pending verification',
          channel_unavailable: 'Channel unavailable', revoked: 'Revoked'
        }[row.status] || row.status))));
        item.appendChild(top);
        var remove = el('button', 'btn danger small', t('Remove'));
        remove.style.marginTop = '10px';
        remove.onclick = function () {
          api('/api/safety/contacts/' + row.id, { method: 'DELETE' }).then(function () { loadContacts(); });
        };
        item.appendChild(remove);
        box.appendChild(item);
      });
    });
  }

  function addContact() {
    var name = document.getElementById('sg-c-name').value.trim();
    var channel = document.getElementById('sg-c-channel').value;
    var value = document.getElementById('sg-c-value').value.trim();
    var box = document.getElementById('sg-contacts');
    api('/api/safety/contacts', {
      method: 'POST', body: { name: name, channel: channel, value: value }
    }).then(function (r) {
      if (!r.ok) { flash(box, r.data.message || t('Something went wrong. Try again.'), 'err'); return; }
      flash(box, r.data.message || t('Saved.'), r.data.delivered ? 'ok' : 'info');
      document.getElementById('sg-c-name').value = '';
      document.getElementById('sg-c-value').value = '';
      loadContacts();
    });
  }

  function loadPolicy() {
    api('/api/safety/consent').then(function (result) {
      if (!result.ok) return;
      var box = document.getElementById('sg-policy');
      if (!box) return;
      var policy = result.data.policy || {};
      box.innerHTML = '';
      [['collected', policy.collected], ['why', policy.why], ['who', policy.who],
        ['kept', policy.kept], ['stop', policy.stop]].forEach(function (pair) {
        if (!pair[1]) return;
        var p = el('p', null, esc(pair[1]));
        p.style.margin = '6px 0';
        box.appendChild(p);
      });
    });
  }

  function bootSafety() {
    translate();
    var token = SG.token();
    if (!token) { needSignIn(document.getElementById('sg-mount')); return; }
    var params = new URLSearchParams(location.search);
    var verify = params.get('verify_contact');
    if (verify) {
      api('/api/safety/contacts/verify', { method: 'POST', body: { token: verify } })
        .then(function (r) {
          flash(document.getElementById('sg-flash'),
            r.ok ? (LANG === 'ar' ? 'جهة الاتصال اتأكدت.' : 'Contact confirmed.')
                 : (r.data.message || t('Something went wrong. Try again.')),
            r.ok ? 'ok' : 'err');
        });
    }
    loadOverview();
    api('/api/safety/config').then(function (r) { if (r.ok) fillTypes(r.data); });
    var save = document.getElementById('sg-save-schedule');
    if (save) {
      save.onclick = function () {
        api('/api/safety/session/settings', {
          method: 'POST',
          body: {
            checkin_interval_min: parseInt(document.getElementById('sg-interval').value, 10) / 60,
            grace_minutes: parseInt(document.getElementById('sg-grace').value, 10),
            escalation_enabled: document.getElementById('sg-escalate').checked
          }
        }).then(function (r) {
          flash(document.getElementById('sg-flash'), r.ok ? t('Saved.') : (r.data.message || t('Something went wrong. Try again.')),
            r.ok ? 'ok' : 'err');
          if (r.ok) loadOverview();
        });
      };
    }
    var enable = document.getElementById('sg-enable-location');
    if (enable) {
      enable.onclick = function () {
        api('/api/safety/overview').then(function (r) {
          requestGeoAndStart(r.ok ? r.data.session : null);
          setTimeout(loadOverview, 800);
        });
      };
    }
    var send = document.getElementById('sg-send-request');
    if (send) send.onclick = sendRequest;
    var add = document.getElementById('sg-add-contact');
    if (add) add.onclick = addContact;
    var del = document.getElementById('sg-delete-history');
    if (del) {
      del.onclick = function () {
        if (!window.confirm(LANG === 'ar' ? 'تمسح كل نقاط موقعك دلوقتي؟' : 'Delete every stored location point now?')) return;
        api('/api/safety/locations', { method: 'DELETE' }).then(function (r) {
          if (r.ok) {
            flash(document.getElementById('sg-flash'), t('Deleted') + ' (' + r.data.deleted + ')', 'ok');
            loadHistory();
            loadOverview();
          }
        });
      };
    }
    window.addEventListener('online', function () {
      api('/api/safety/overview').then(function (r) {
        if (r.ok) flushQueue(r.data.session && r.data.session.id);
      });
      loadOverview();
    });
    window.addEventListener('offline', function () { renderTiles({ session: null, location: {}, trusted_contacts: {} }); });
    setInterval(function () {
      api('/api/safety/overview').then(function (r) {
        if (r.ok && r.data.session) flushQueue(r.data.session.id);
      });
    }, 45000);
  }

  // ================================================================ CASE PAGE
  function bootCase() {
    translate();
    var mount = document.getElementById('sg-mount');
    if (!SG.token()) { needSignIn(mount); return; }
    var ref = new URLSearchParams(location.search).get('ref');
    if (!ref) { mount.innerHTML = '<p class="empty">' + esc(t('No case selected')) + '</p>'; return; }
    function load() {
      api('/api/safety/cases/' + encodeURIComponent(ref)).then(function (r) {
        if (!r.ok) {
          mount.innerHTML = '<div class="card"><p class="empty">' + esc(r.data.message || t('Not authorized')) + '</p></div>';
          return;
        }
        var row = r.data.case;
        mount.innerHTML = '';
        var card = el('div', 'card');
        var top = el('div', 'sec-head');
        top.appendChild(el('h2', null, esc(row.type_label)));
        top.appendChild(el('span', 'pill ' + (row.priority === 'emergency' ? 'emergency' : row.priority === 'high' ? 'high' : ''),
          esc(row.status.replace(/_/g, ' '))));
        card.appendChild(top);
        var kv = el('div', 'kv');
        [['Case reference', row.ref], ['Opened', fmtDate(row.created_at)],
          ['Status', row.status.replace(/_/g, ' ')], ['Priority', row.priority],
          ['Support', row.assigned_username || '-']].forEach(function (pair) {
          kv.appendChild(el('div', 'k', esc(t(pair[0]))));
          kv.appendChild(el('div', null, esc(pair[1])));
        });
        card.appendChild(kv);
        card.appendChild(el('p', 'hint', esc(row.description || '')));
        var shareBits = [];
        if (row.share_latest_location) shareBits.push(LANG === 'ar' ? 'آخر موقع' : 'latest location');
        if (row.share_history) shareBits.push(LANG === 'ar' ? 'تاريخ 24 ساعة' : '24-hour history');
        card.appendChild(el('p', 'hint', esc((LANG === 'ar' ? 'مشارك مع الدعم: ' : 'Shared with support: ')
          + (shareBits.length ? shareBits.join(' + ') : (LANG === 'ar' ? 'مفيش موقع' : 'no location')))));
        mount.appendChild(card);

        var msgCard = el('div', 'card');
        msgCard.style.marginTop = '14px';
        msgCard.appendChild(el('h3', null, esc(t('Messages'))));
        var list = el('div', 'msgs');
        list.style.marginTop = '10px';
        (row.messages || []).forEach(function (m) {
          var bubble = el('div', 'msg ' + (m.from === 'agent' ? 'agent' : 'mine'));
          bubble.textContent = m.body;
          bubble.appendChild(el('span', 'meta', esc((m.from === 'agent' ? t('Support') : t('You')) + ' · ' + fmtDate(m.at))));
          list.appendChild(bubble);
        });
        msgCard.appendChild(list);
        var input = el('textarea');
        input.placeholder = t('Write a message');
        input.style.marginTop = '12px';
        msgCard.appendChild(input);
        var sendRow = el('div', 'row');
        sendRow.style.marginTop = '10px';
        var send = el('button', 'btn', t('Send'));
        send.onclick = function () {
          if (!input.value.trim()) return;
          api('/api/safety/cases/' + encodeURIComponent(ref) + '/messages', {
            method: 'POST', body: { body: input.value.trim() }
          }).then(function (res) {
            if (res.ok) { input.value = ''; load(); }
            else flash(document.getElementById('sg-flash'), res.data.message || t('Something went wrong. Try again.'), 'err');
          });
        };
        sendRow.appendChild(send);
        msgCard.appendChild(sendRow);
        mount.appendChild(msgCard);

        var tl = el('div', 'card');
        tl.style.marginTop = '14px';
        tl.appendChild(el('h3', null, esc(t('Timeline'))));
        var box = el('div', 'timeline');
        box.style.marginTop = '10px';
        (row.events || []).forEach(function (event) {
          var line = el('div', 'tl');
          line.appendChild(el('b', null, esc(fmtTime(event.at))));
          line.appendChild(el('span', null, esc(event.kind.replace(/_/g, ' '))));
          box.appendChild(line);
        });
        tl.appendChild(box);
        if (row.status === 'new' || row.status === 'pending_review') {
          var close = el('button', 'btn danger small', t('Close request'));
          close.style.marginTop = '12px';
          close.onclick = function () {
            api('/api/safety/cases/' + encodeURIComponent(ref) + '/close', { method: 'POST', body: {} })
              .then(function (res) { if (res.ok) load(); });
          };
          tl.appendChild(close);
        }
        mount.appendChild(tl);
        api('/api/safety/cases/' + encodeURIComponent(ref) + '/read', { method: 'POST', body: {} });
      });
    }
    load();
  }

  // ================================================================ OPS PAGE
  var opsState = { ref: null, role: null, status: '', priority: '', query: '' };
  var NEXT_STATUS = {
    new: ['pending_review', 'assigned', 'closed'],
    pending_review: ['assigned', 'closed'],
    assigned: ['contacting', 'in_progress', 'closed'],
    contacting: ['awaiting_tourist', 'in_progress', 'escalated', 'closed'],
    awaiting_tourist: ['in_progress', 'escalated', 'closed'],
    in_progress: ['awaiting_tourist', 'escalated', 'resolved', 'closed'],
    escalated: ['in_progress', 'resolved', 'closed'],
    resolved: ['closed'],
    closed: []
  };

  function bootOps() {
    translate();
    var mount = document.getElementById('sg-mount');
    if (!SG.token()) { needSignIn(mount); return; }
    api('/api/safety/ops/summary').then(function (r) {
      if (r.status === 401) { needSignIn(mount); return; }
      if (r.status === 403) {
        mount.innerHTML = '<div class="card"><p class="empty">' + esc(t('Staff only.')) + '</p></div>';
        return;
      }
      opsState.role = r.data.role;
      mount.innerHTML = '';
      var tiles = el('div', 'grid');
      var counts = r.data.counts || {};
      [['Open cases', counts.open], ['Emergencies', counts.emergency], ['New', counts.new],
        ['Missed check-ins', counts.missed_checkins], ['Awaiting tourist', counts.awaiting_tourist],
        ['Assigned to me', counts.assigned_to_me], ['Resolved in 24h', counts.resolved_24h]
      ].forEach(function (pair) {
        tiles.appendChild(tile(pair[0], String(pair[1] == null ? 0 : pair[1]), null,
          pair[0] === 'Emergencies' && pair[1] ? 'bad' : ''));
      });
      mount.appendChild(tiles);

      var filters = el('div', 'row');
      filters.style.margin = '16px 0';
      var statusSel = el('select');
      statusSel.style.maxWidth = '210px';
      [['', 'All'], ['new', 'new'], ['pending_review', 'pending review'], ['assigned', 'assigned'],
        ['contacting', 'contacting'], ['awaiting_tourist', 'awaiting tourist'],
        ['in_progress', 'in progress'], ['escalated', 'escalated'], ['resolved', 'resolved'],
        ['closed', 'closed']].forEach(function (pair) {
        var opt = el('option', null, esc(pair[1] === 'All' ? t('All') : pair[1]));
        opt.value = pair[0];
        statusSel.appendChild(opt);
      });
      var prioritySel = el('select');
      prioritySel.style.maxWidth = '180px';
      [['', 'All'], ['emergency', 'emergency'], ['high', 'high'], ['normal', 'normal']].forEach(function (pair) {
        var opt = el('option', null, esc(pair[1] === 'All' ? t('All') : pair[1]));
        opt.value = pair[0];
        prioritySel.appendChild(opt);
      });
      var refInput = el('input');
      refInput.type = 'text';
      refInput.placeholder = 'SG-';
      refInput.style.maxWidth = '160px';
      var apply = el('button', 'btn small', t('Filter'));
      apply.onclick = function () {
        opsState.status = statusSel.value;
        opsState.priority = prioritySel.value;
        opsState.query = refInput.value.trim();
        loadOpsCases();
      };
      filters.appendChild(statusSel);
      filters.appendChild(prioritySel);
      filters.appendChild(refInput);
      filters.appendChild(apply);
      mount.appendChild(filters);

      var split = el('div', 'ops');
      var listCard = el('div', 'card');
      listCard.appendChild(el('h3', null, esc(t('Open cases'))));
      var list = el('div', 'list');
      list.id = 'sg-ops-list';
      list.style.marginTop = '10px';
      listCard.appendChild(list);
      split.appendChild(listCard);
      var detail = el('div', 'card');
      detail.id = 'sg-ops-detail';
      detail.appendChild(el('p', 'empty', esc(t('Select a case from the list.'))));
      split.appendChild(detail);
      mount.appendChild(split);

      if (opsState.role === 'manager') {
        var auditCard = el('div', 'card');
        auditCard.style.marginTop = '16px';
        auditCard.appendChild(el('h3', null, esc(t('Access log'))));
        var auditBox = el('div', 'list');
        auditBox.id = 'sg-ops-audit';
        auditBox.style.marginTop = '10px';
        auditCard.appendChild(auditBox);
        mount.appendChild(auditCard);
        api('/api/safety/ops/audit').then(function (res) {
          if (!res.ok) return;
          if (!res.data.entries.length) auditBox.appendChild(el('p', 'empty', esc(t('None yet'))));
          res.data.entries.forEach(function (entry) {
            auditBox.appendChild(el('div', 'item', '<div class="m">' + esc(
              fmtDate(entry.at) + ' · ' + entry.actor + ' · ' + entry.kind
              + (entry.case_ref ? ' · ' + entry.case_ref : '')) + '</div>'));
          });
        });
      }
      loadOpsCases();
    });
  }

  function loadOpsCases() {
    var list = document.getElementById('sg-ops-list');
    if (!list) return;
    list.innerHTML = '<div class="skeleton"></div>';
    var query = [];
    if (opsState.status) query.push('status=' + encodeURIComponent(opsState.status));
    if (opsState.priority) query.push('priority=' + encodeURIComponent(opsState.priority));
    if (opsState.query) query.push('ref=' + encodeURIComponent(opsState.query));
    api('/api/safety/ops/cases' + (query.length ? '?' + query.join('&') : '')).then(function (r) {
      if (!r.ok) { list.innerHTML = '<p class="empty">' + esc(r.data.message || t('Something went wrong. Try again.')) + '</p>'; return; }
      list.innerHTML = '';
      if (!r.data.cases.length) { list.appendChild(el('p', 'empty', esc(t('No requests yet.')))); return; }
      r.data.cases.forEach(function (row) {
        var item = el('div', 'case-row' + (row.ref === opsState.ref ? ' on' : ''));
        item.appendChild(el('div', 'r', esc(row.ref)));
        item.appendChild(el('div', 'm', esc(row.type_label + ' · ' + row.status.replace(/_/g, ' ')
          + (row.assigned_username ? ' · ' + row.assigned_username : ''))));
        item.appendChild(el('div', 'm', esc(fmtDate(row.created_at)
          + (row.staff_unread ? ' · ' + row.staff_unread + ' ' + t('Messages') : ''))));
        item.onclick = function () { opsState.ref = row.ref; openOpsCase(row.ref); loadOpsCases(); };
        list.appendChild(item);
      });
    });
  }

  function openOpsCase(ref) {
    var detail = document.getElementById('sg-ops-detail');
    if (!detail) return;
    detail.innerHTML = '<div class="skeleton"></div>';
    api('/api/safety/ops/cases/' + encodeURIComponent(ref)).then(function (r) {
      if (!r.ok) {
        detail.innerHTML = '<p class="empty">' + esc(r.data.message || t('Not authorized')) + '</p>';
        return;
      }
      var data = r.data;
      var row = data.case;
      detail.innerHTML = '';
      var head = el('div', 'sec-head');
      head.appendChild(el('h2', null, esc(row.ref + ' · ' + row.type_label)));
      head.appendChild(el('span', 'pill ' + (row.priority === 'emergency' ? 'emergency' : row.priority === 'high' ? 'high' : ''),
        esc(row.priority + ' · ' + row.status.replace(/_/g, ' '))));
      detail.appendChild(head);

      var kv = el('div', 'kv');
      [['Opened', fmtDate(row.created_at)], ['Updated', fmtDate(row.updated_at)],
        ['Tourist', (data.tourist && data.tourist.username) || row.assigned_username || '-'],
        ['Country', (data.tourist && data.tourist.country) || '-'],
        ['Support', row.assigned_username || '-']
      ].forEach(function (pair) {
        kv.appendChild(el('div', 'k', esc(t(pair[0]))));
        kv.appendChild(el('div', null, esc(pair[1])));
      });
      detail.appendChild(kv);
      detail.appendChild(el('p', 'hint', esc(row.description || '')));

      var actions = el('div', 'row');
      actions.style.margin = '12px 0';
      var assign = el('button', 'btn small ghost', t('Assign to me'));
      assign.onclick = function () {
        api('/api/safety/ops/cases/' + ref + '/assign', { method: 'POST', body: {} })
          .then(function (res) { if (res.ok) openOpsCase(ref); else flash(document.getElementById('sg-flash'), res.data.message, 'err'); });
      };
      actions.appendChild(assign);
      (NEXT_STATUS[row.status] || []).forEach(function (next) {
        var btn = el('button', 'btn small ' + (next === 'closed' ? 'danger' : 'plain'), esc(next.replace(/_/g, ' ')));
        btn.onclick = function () {
          api('/api/safety/ops/cases/' + ref + '/status', { method: 'POST', body: { status: next } })
            .then(function (res) {
              if (res.ok) { openOpsCase(ref); loadOpsCases(); }
              else flash(document.getElementById('sg-flash'), res.data.message || t('Something went wrong. Try again.'), 'err');
            });
        };
        actions.appendChild(btn);
      });
      detail.appendChild(actions);

      var locCard = el('div', 'item');
      locCard.appendChild(el('div', 't', esc(t('Authorized location'))));
      if (data.authorized_locations && data.authorized_locations.latest) {
        locCard.appendChild(el('div', 'm', esc((LANG === 'ar' ? 'آخر نقطة: ' : 'Latest: ')
          + fmtDate(data.authorized_locations.latest.recorded_at))));
        var mapBox = el('div');
        mapBox.id = 'sg-ops-map';
        mapBox.style.cssText = 'height:260px;margin-top:10px;border-radius:12px;border:1px solid var(--line)';
        locCard.appendChild(mapBox);
        var points = data.authorized_locations.history && data.authorized_locations.history.length
          ? data.authorized_locations.history
          : [data.authorized_locations.latest];
        setTimeout(function () { drawMap('sg-ops-map', points); }, 30);
        if (data.authorized_locations.gaps && data.authorized_locations.gaps.length) {
          locCard.appendChild(el('div', 'm', esc(t('Gaps in the route') + ': '
            + data.authorized_locations.gaps.map(function (g) { return g.minutes + 'm'; }).join(', '))));
        }
      } else {
        locCard.appendChild(el('p', 'hint', esc(t('The tourist did not authorize location for this case.'))));
      }
      detail.appendChild(locCard);

      if (data.checkins && data.checkins.length) {
        var ciCard = el('div', 'item');
        ciCard.appendChild(el('div', 't', esc(t('Check-ins'))));
        data.checkins.slice(0, 10).forEach(function (c) {
          ciCard.appendChild(el('div', 'm', esc(c.status + ' · ' + fmtDate(c.due_at)
            + (c.confirmed_at ? ' · ' + t('Verified') + ' ' + fmtDate(c.confirmed_at) : ''))));
        });
        detail.appendChild(ciCard);
      }

      var msgCard = el('div', 'item');
      msgCard.appendChild(el('div', 't', esc(t('Messages'))));
      var msgs = el('div', 'msgs');
      msgs.style.marginTop = '10px';
      (row.messages || []).forEach(function (m) {
        var bubble = el('div', 'msg ' + (m.from === 'agent' ? 'agent' : ''));
        bubble.textContent = m.body;
        bubble.appendChild(el('span', 'meta', esc((m.from === 'agent' ? t('Support') : t('You')) + ' · ' + fmtDate(m.at))));
        msgs.appendChild(bubble);
      });
      msgCard.appendChild(msgs);
      var reply = el('textarea');
      reply.placeholder = t('Write a message');
      reply.style.marginTop = '10px';
      msgCard.appendChild(reply);
      var sendRow = el('div', 'row');
      sendRow.style.marginTop = '8px';
      var send = el('button', 'btn small', t('Send'));
      send.onclick = function () {
        if (!reply.value.trim()) return;
        api('/api/safety/ops/cases/' + ref + '/messages', { method: 'POST', body: { body: reply.value.trim() } })
          .then(function (res) { if (res.ok) openOpsCase(ref); });
      };
      sendRow.appendChild(send);
      msgCard.appendChild(sendRow);
      detail.appendChild(msgCard);

      var noteCard = el('div', 'item');
      noteCard.appendChild(el('div', 't', esc(t('Internal notes (never shown to the tourist)'))));
      (data.notes || []).forEach(function (note) {
        noteCard.appendChild(el('div', 'm', esc(note.author + ' · ' + fmtDate(note.at) + ' — ' + note.body)));
      });
      var noteInput = el('textarea');
      noteInput.placeholder = t('Add note');
      noteInput.style.marginTop = '10px';
      noteCard.appendChild(noteInput);
      var noteBtn = el('button', 'btn small plain', t('Add note'));
      noteBtn.style.marginTop = '8px';
      noteBtn.onclick = function () {
        if (!noteInput.value.trim()) return;
        api('/api/safety/ops/cases/' + ref + '/notes', { method: 'POST', body: { body: noteInput.value.trim() } })
          .then(function (res) { if (res.ok) openOpsCase(ref); });
      };
      noteCard.appendChild(noteBtn);
      detail.appendChild(noteCard);

      var sumCard = el('div', 'item');
      sumCard.appendChild(el('div', 't', esc(t('Case summary'))));
      sumCard.appendChild(el('p', 'hint', esc(t('Rule-based summary, built from the case rows only.'))));
      var sumBtn = el('button', 'btn small plain', t('Summary'));
      sumBtn.onclick = function () {
        api('/api/safety/ops/cases/' + ref + '/summary').then(function (res) {
          if (!res.ok) return;
          sumBox.innerHTML = '';
          res.data.lines.forEach(function (line) {
            sumBox.appendChild(el('div', 'm', esc(line)));
          });
        });
      };
      var sumBox = el('div');
      sumBox.style.marginTop = '8px';
      sumCard.appendChild(sumBtn);
      sumCard.appendChild(sumBox);
      detail.appendChild(sumCard);

      var tlCard = el('div', 'item');
      tlCard.appendChild(el('div', 't', esc(t('Timeline'))));
      (data.events || []).forEach(function (event) {
        tlCard.appendChild(el('div', 'm', esc(fmtTime(event.at) + ' · ' + event.kind.replace(/_/g, ' ')
          + (event.actor ? ' · ' + event.actor : ''))));
      });
      detail.appendChild(tlCard);
    });
  }

  // ---------------------------------------------------------------- boot
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
  function boot() {
    if (PAGE === 'ops') bootOps();
    else if (PAGE === 'case') bootCase();
    else bootSafety();
  }
})();
