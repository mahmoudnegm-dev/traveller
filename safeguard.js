/* SafeGuard 360 - the pages that talk to /api/safety.
 *
 * One file for the three pages; the page says which one it is in
 * <html data-page="safety|case|ops">. English is the source text and every
 * string has an Arabic twin, so no dialog, error or badge is ever left in
 * English when the page is Arabic.
 *
 * The look is the site's own: navy #0b0f19, card #151b2c, gold #d4af37,
 * Satoshi for text and Cinzel for headings, the same nav on top.
 */
(function () {
  'use strict';

  // The API base. On the live site the pages are static files on the site's
  // host and the API is the traveller deployment; on a preview deployment the
  // pages and the API share an origin, so the preview tests itself.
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
    'If you are in immediate danger, call the local emergency services first. Our team is not an emergency service.': [
      'If you are in immediate danger, call the local emergency services first. Our team is not an emergency service.',
      'لو انت في خطر فوري اتصل بخدمات الطوارئ المحلية الأول. فريقنا مش جهة طوارئ.'],
    'Overview': ['Overview', 'نظرة عامة'],
    'Map': ['Map', 'الخريطة'],
    'Check-in': ['Check-in', 'التشيك-إن'],
    'Help': ['Help', 'مساعدة'],
    'Cases': ['Cases', 'الحالات'],
    'Live location': ['Live location', 'الموقع المباشر'],
    'Safety check-in': ['Safety check-in', 'التشيك-إن الأمني'],
    'Quick assistance': ['Quick assistance', 'مساعدة سريعة'],
    'Emergency assistance': ['Emergency assistance', 'مساعدة طوارئ'],
    'Location history': ['Location history', 'تاريخ الموقع'],
    'Support cases': ['Support cases', 'حالات الدعم'],
    'Our team answers here.': ['Our team answers here.', 'فريقنا بيرد هنا.'],
    'Write what happened, and where you are.': ['Write what happened, and where you are.', 'اكتب إيه اللي حصل وانت فين.'],
    'Police': ['Police', 'الشرطة'],
    'Ambulance': ['Ambulance', 'الإسعاف'],
    'Tourist police': ['Tourist police', 'شرطة السياحة'],
    'Fire': ['Fire', 'المطافئ'],
    'Request emergency assistance from support': ['Request emergency assistance from support', 'اطلب مساعدة طوارئ من الدعم'],
    'A short confirmation comes first so a request is never sent by accident.': [
      'A short confirmation comes first so a request is never sent by accident.',
      'فيه تأكيد قصير الأول عشان الطلب ميبعتش بالغلط.'],
    'Recorded points': ['Recorded points', 'النقاط المسجلة'],
    'Time': ['Time', 'الوقت'],
    'Coordinates': ['Coordinates', 'الإحداثيات'],
    'Accuracy': ['Accuracy', 'الدقة'],
    'Channel': ['Channel', 'القناة'],
    'Support case': ['Support case', 'حالة الدعم'],
    'Connecting': ['Connecting', 'جاري الاتصال'],
    'Live': ['Live', 'متصل'],
    'Offline': ['Offline', 'غير متصل'],
    'Remaining': ['Remaining', 'الباقي'],
    'Overdue': ['Overdue', 'متأخر'],
    'Scheduled': ['Scheduled', 'مجدول'],
    'No check-in scheduled': ['No check-in scheduled', 'مفيش تشيك-إن مجدول'],
    'Conversation': ['Conversation', 'المحادثة'],
    'Internal notes': ['Internal notes', 'ملاحظات داخلية'],
    'Timeline': ['Timeline', 'الخط الزمني'],
    'Location': ['Location', 'الموقع'],
    'Refresh': ['Refresh', 'تحديث'],
    'Safety session': ['Safety session', 'جلسة الأمان'],
    'Active': ['Active', 'شغالة'],
    'Paused': ['Paused', 'متوقفة مؤقتًا'],
    'Ended': ['Ended', 'خلصت'],
    'Not started': ['Not started', 'مبتدية'],
    'Location permission': ['Location permission', 'إذن الموقع'],
    'Location sharing': ['Location sharing', 'مشاركة الموقع'],
    'Last location update': ['Last location update', 'آخر تحديث للموقع'],
    'Next check-in': ['Next check-in', 'التشيك-إن الجاي'],
    'Trusted contacts': ['Trusted contacts', 'جهات اتصال موثوقة'],
    'Open requests': ['Open requests', 'طلبات مفتوحة'],
    'Connection': ['Connection', 'الاتصال'],
    'Granted': ['Granted', 'تم السماح'],
    'Denied': ['Denied', 'مرفوض'],
    'Unavailable': ['Unavailable', 'مش متاح'],
    'Not requested': ['Not requested', 'مطلوبش'],
    'Not supported by this browser': ['Not supported by this browser', 'المتصفح ده مش بيدعمها'],
    'On': ['On', 'شغالة'],
    'Off': ['Off', 'مقفولة'],
    'Unknown': ['Unknown', 'مش معروف'],
    'No location received yet': ['No location received yet', 'مفيش موقع وصل لسه'],
    'Stale - current location unavailable': ['Stale - current location unavailable', 'قديم - الموقع الحالي مش متاح'],
    'No points recorded yet': ['No points recorded yet', 'مفيش نقاط متسجلة لسه'],
    'Enable location': ['Enable location', 'اسمح بالموقع'],
    'Start safety session': ['Start safety session', 'ابدأ جلسة أمان'],
    'Pause sharing': ['Pause sharing', 'وقّف المشاركة'],
    'Resume sharing': ['Resume sharing', 'كمّل المشاركة'],
    'End session': ['End session', 'أنهِ الجلسة'],
    "I'm safe": ["I'm safe", 'أنا بخير'],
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
    'Confirm': ['Confirm', 'تأكيد'],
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
    'A missed check-in is not proof that something happened to you. It only tells our team to check in.': [
      'A missed check-in is not proof that something happened to you. It only tells our team to check in.',
      'التشيك-إن الفايت مش دليل إن حصل حاجة. هو بس بيقول لفريقنا يتواصل.'],
    'Ask for help': ['Ask for help', 'اطلب مساعدة'],
    'Describe the problem': ['Describe the problem', 'اوصف المشكلة'],
    'Share my latest location with the support team': ['Share my latest location with the support team', 'شارك آخر موقع مع فريق الدعم'],
    'Share my 24-hour location history with the support team': ['Share my 24-hour location history with the support team', 'شارك تاريخ موقعي 24 ساعة مع فريق الدعم'],
    'Send request': ['Send request', 'ابعت الطلب'],
    'Your request is open': ['Your request is open', 'طلبك مفتوح'],
    'Case reference': ['Case reference', 'رقم الحالة'],
    'Track it': ['Track it', 'تابعها'],
    'Emergency - immediate danger': ['Emergency - immediate danger', 'طوارئ - خطر فوري'],
    'Lost or unable to find destination': ['Lost or unable to find destination', 'تايه أو مش لاقي المكان'],
    'Transportation problem': ['Transportation problem', 'مشكلة مواصلات'],
    'Medical assistance information': ['Medical assistance information', 'معلومات مساعدة طبية'],
    'Lost belongings': ['Lost belongings', 'أغراض ضايعة'],
    'Communication or language problem': ['Communication or language problem', 'مشكلة تواصل أو لغة'],
    'Safety concern': ['Safety concern', 'قلق على الأمان'],
    'Other': ['Other', 'حاجة تانية'],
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
    'Try again': ['Try again', 'جرب تاني'],
    'Could not reach the server.': ['Could not reach the server.', 'مش قادرين نوصل للسيرفر.'],
    'Session started.': ['Session started.', 'الجلسة بدأت.'],
    'Sharing paused.': ['Sharing paused.', 'المشاركة اتوقفت.'],
    'Sharing resumed.': ['Sharing resumed.', 'المشاركة رجعت.'],
    'Session ended. Location collection stopped.': ['Session ended. Location collection stopped.', 'الجلسة خلصت. تسجيل الموقع وقف.'],
    'End this session? Location collection stops immediately.': ['End this session? Location collection stops immediately.', 'تنهي الجلسة؟ تسجيل الموقع هيقف حالًا.'],
    'Loading...': ['Loading...', 'جاري التحميل...'],
    'Case': ['Case', 'الحالة'],
    'Status': ['Status', 'الحالة'],
    'Priority': ['Priority', 'الأولوية'],
    'Opened': ['Opened', 'اتفتحت'],
    'Updated': ['Updated', 'آخر تحديث'],
    'Tourist': ['Tourist', 'السايح'],
    'Country': ['Country', 'البلد'],
    'Support': ['Support', 'الدعم'],
    'Messages': ['Messages', 'الرسائل'],
    'Write a message': ['Write a message', 'اكتب رسالة'],
    'Send': ['Send', 'ابعت'],
    'Close request': ['Close request', 'اقفل الطلب'],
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
    'Emergency': ['Emergency', 'طوارئ'],
    'High': ['High', 'عالي'],
    'Normal': ['Normal', 'عادي'],
    'Gaps in the route': ['Gaps in the route', 'فجوات في المسار'],
    'No gaps recorded.': ['No gaps recorded.', 'مفيش فجوات متسجلة.'],
    'The map draws only the points that were actually recorded. Nothing is filled in between them.': [
      'The map draws only the points that were actually recorded. Nothing is filled in between them.',
      'الخريطة بترسم بس النقاط اللي اتسجلت فعلًا. مفيش أي حاجة بتتحط بينهم.'],
    'Latest known location': ['Latest known location', 'آخر موقع معروف'],
    'Queued updates': ['Queued updates', 'تحديثات في الانتظار'],
    'Send emergency request': ['Send emergency request', 'ابعت طلب الطوارئ'],
    'Emergency requests reach the team immediately.': ['Emergency requests reach the team immediately.', 'طلبات الطوارئ بتوصل للفريق فورًا.'],
    'Your emergency request is open': ['Your emergency request is open', 'طلب الطوارئ بتاعك مفتوح'],
    'No location shared': ['No location shared', 'مفيش موقع متشارك'],
    'Shared with support': ['Shared with support', 'متشارك مع الدعم'],
    'latest location': ['latest location', 'آخر موقع'],
    '24-hour history': ['24-hour history', 'تاريخ 24 ساعة'],
    'no location': ['no location', 'مفيش موقع'],
    'Phone contacts need SMS, which the platform does not send in Phase 1. Add an email address instead - it is the only channel that can be verified today.': [
      'Phone contacts need SMS, which the platform does not send in Phase 1. Add an email address instead - it is the only channel that can be verified today.',
      'جهات الاتصال بالموبايل محتاجة SMS، والمنصة مبتبعتش SMS في المرحلة الأولى. ضيف إيميل بدلًا منها - ده القناة الوحيدة اللي بتتأكد النهاردة.'],
    'None yet': ['None yet', 'مفيش لسه'],
    'Reminder': ['Reminder', 'التذكير'],
    'Check-in due': ['Check-in due', 'التشيك-إن مستحق'],
    'Last 24 hours': ['Last 24 hours', 'آخر 24 ساعة'],
    'No messages yet.': ['No messages yet.', 'مفيش رسائل لسه.'],
    'Pending review': ['Pending review', 'مراجعة أولية'],
    'Assigned': ['Assigned', 'مسندة'],
    'Contacting': ['Contacting', 'جاري التواصل'],
    'In progress': ['In progress', 'جاري العمل'],
    'Escalated': ['Escalated', 'مصعّدة'],
    'Resolved': ['Resolved', 'اتحلت'],
    'Closed': ['Closed', 'مقفولة'],
    'new': ['new', 'جديدة'],
    'pending review': ['pending review', 'مراجعة أولية'],
    'assigned': ['assigned', 'مسندة'],
    'contacting': ['contacting', 'جاري التواصل'],
    'awaiting tourist': ['awaiting tourist', 'مستنية السايح'],
    'in progress': ['in progress', 'جاري العمل'],
    'escalated': ['escalated', 'مصعّدة'],
    'resolved': ['resolved', 'اتحلت'],
    'closed': ['closed', 'مقفولة'],
    'confirmed': ['confirmed', 'متأكد'],
    'pending': ['pending', 'مستني'],
    'reminded': ['reminded', 'اتفكّر'],
    'missed': ['missed', 'فايت'],
    'cancelled': ['cancelled', 'ملغي'],
    'scheduled': ['scheduled', 'مجدول'],
    'Not an emergency service: in immediate danger, call the emergency services above first.': [
      'Not an emergency service: in immediate danger, call the emergency services above first.',
      'المنصة مش جهة إسعاف أو شرطة: لو انت في خطر فوري اتصل بأرقام الطوارئ اللي فوق الأول.'],
    'Not an emergency service: in immediate danger, call 122 (police), 123 (ambulance) or 126 (tourist police) first.': [
      'Not an emergency service: in immediate danger, call 122 (police), 123 (ambulance) or 126 (tourist police) first.',
      'المنصة مش جهة إسعاف أو شرطة: لو انت في خطر فوري اتصل بـ122 (الشرطة) أو 123 (الإسعاف) أو 126 (شرطة السياحة) الأول.'],
    'Emergency requests reach the team immediately.': [
      'Emergency requests reach the team immediately.',
      'طلبات الطوارئ بتوصل للفريق فورًا.'],
    'ok': ['ok', 'تم']
  };

  function t(key) {
    var pair = DICT[key];
    if (!pair) return key;
    return LANG === 'ar' ? pair[1] : pair[0];
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function el(tag, cls, html) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (html != null) node.innerHTML = html;
    return node;
  }

  function $(id) { return document.getElementById(id); }

  function token() {
    try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  }

  var LOCALE = function () { return LANG === 'ar' ? 'ar-EG' : 'en-GB'; };

  function fmtDate(iso) {
    if (!iso) return '-';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '-';
    try {
      return new Intl.DateTimeFormat(LOCALE(), {
        day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false
      }).format(d);
    } catch (e) { return d.toISOString().slice(0, 16).replace('T', ' '); }
  }

  function fmtTime(iso) {
    if (!iso) return '-';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '-';
    try {
      return new Intl.DateTimeFormat(LOCALE(), {
        hour: '2-digit', minute: '2-digit', hour12: false
      }).format(d);
    } catch (e) { return d.toISOString().slice(11, 16); }
  }

  function fmtRelative(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    var diff = Math.round((d.getTime() - Date.now()) / 60000);
    var abs = Math.abs(diff);
    var unit = abs < 60 ? 'minute' : abs < 1440 ? 'hour' : 'day';
    try {
      var rtf = new Intl.RelativeTimeFormat(LOCALE(), { numeric: 'auto' });
      var value = unit === 'minute' ? diff : unit === 'hour' ? Math.round(diff / 60) : Math.round(diff / 1440);
      return rtf.format(value, unit);
    } catch (e) { return fmtDate(iso); }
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
    }).catch(function () {
      return { ok: false, status: 0, data: { message: t('Could not reach the server.') } };
    });
  }

  function toast(message, kind) {
    var box = $('sg-toasts');
    if (!box) return;
    var node = el('div', 'toast ' + (kind || 'info'));
    var icon = kind === 'ok' ? 'fa-circle-check' : kind === 'err' ? 'fa-circle-exclamation' : 'fa-circle-info';
    node.innerHTML = '<i class="fa-solid ' + icon + '" aria-hidden="true"></i><span>' + esc(message) + '</span>';
    box.appendChild(node);
    setTimeout(function () { if (node.parentNode) node.parentNode.removeChild(node); }, 5200);
  }

  function inlineError(message, retry) {
    var box = $('sg-flash');
    if (!box) return;
    box.hidden = false;
    box.innerHTML = '';
    box.appendChild(el('i', 'fa-solid fa-triangle-exclamation'));
    var body = el('div');
    body.appendChild(el('div', null, esc(message)));
    if (retry) {
      var again = el('button', 'btn quiet sm', t('Try again'));
      again.type = 'button';
      again.style.marginTop = '8px';
      again.onclick = function () { box.hidden = true; retry(); };
      body.appendChild(again);
    }
    box.appendChild(body);
  }

  function clearError() {
    var box = $('sg-flash');
    if (box) { box.hidden = true; box.innerHTML = ''; }
  }

  // One modal for confirmations; returns a promise so a caller can await it.
  function ask(title, lines, confirmLabel, options) {
    return new Promise(function (resolve) {
      var modal = $('sg-modal');
      var opts = options || {};
      $('sg-modal-title').textContent = title;
      var body = $('sg-modal-body');
      body.innerHTML = '';
      (lines || []).forEach(function (line) {
        var p = el('p', null, esc(line));
        p.style.margin = '0 0 8px';
        body.appendChild(p);
      });
      var foot = $('sg-modal-foot');
      foot.innerHTML = '';
      var yes = el('button', 'btn ' + (opts.danger ? 'danger-solid' : ''), esc(confirmLabel || t('Confirm')));
      yes.type = 'button';
      yes.onclick = function () { close(true); };
      var no = el('button', 'btn quiet', t('Cancel'));
      no.type = 'button';
      no.onclick = function () { close(false); };
      foot.appendChild(yes);
      foot.appendChild(no);
      function close(result) {
        modal.hidden = true;
        document.removeEventListener('keydown', onKey);
        resolve(result);
      }
      function onKey(event) {
        if (event.key === 'Escape') close(false);
      }
      document.addEventListener('keydown', onKey);
      modal.hidden = false;
      yes.focus();
    });
  }

  function needSignIn(mount) {
    if (!mount) return;
    mount.innerHTML = '';
    var card = el('div', 'card');
    card.appendChild(el('h2', null, esc(t('Sign in to use SafeGuard 360'))));
    var link = el('a', 'btn', esc(t('Sign in')));
    link.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
    link.style.marginTop = '14px';
    card.appendChild(link);
    mount.appendChild(card);
  }

  function translate(root) {
    var nodes = (root || document).querySelectorAll('[data-i18n]');
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].textContent = t(nodes[i].getAttribute('data-i18n'));
    }
    var holders = (root || document).querySelectorAll('[data-i18n-placeholder]');
    for (var j = 0; j < holders.length; j++) {
      holders[j].setAttribute('placeholder', t(holders[j].getAttribute('data-i18n-placeholder')));
    }
    document.documentElement.lang = LANG;
    document.documentElement.dir = LANG === 'ar' ? 'rtl' : 'ltr';
    document.title = (PAGE === 'ops' ? t('Safety Operations Center')
      : PAGE === 'case' ? t('Support case') : 'SafeGuard 360') + ' | Smart Traveller AI';
  }

  // ------------------------------------------------------ offline queue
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

  // ------------------------------------------------------------- maps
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

  function emptyMap(node, message) {
    node.innerHTML = '<div class="map-empty"><i class="fa-solid fa-map-location-dot" aria-hidden="true"></i><span>'
      + esc(message) + '</span></div>';
  }

  function drawMap(nodeId, points) {
    var node = $(nodeId);
    if (!node) return;
    if (!points || !points.length) {
      emptyMap(node, t('No location received yet'));
      return;
    }
    loadLeaflet().then(function (L) {
      if (node._sgMap) { node._sgMap.remove(); node._sgMap = null; }
      node.innerHTML = '';
      var map = L.map(nodeId, { zoomControl: true, attributionControl: true, scrollWheelZoom: false });
      node._sgMap = map;
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19, attribution: '&copy; OpenStreetMap'
      }).addTo(map);
      var latlngs = points.map(function (p) { return [p.lat, p.lng]; });
      if (latlngs.length > 1) {
        L.polyline(latlngs, { color: '#d4af37', weight: 3, opacity: .85 }).addTo(map);
      }
      latlngs.forEach(function (ll, index) {
        var first = index === 0, last = index === latlngs.length - 1;
        L.circleMarker(ll, {
          radius: first || last ? 8 : 4.5,
          color: first ? '#34d399' : last ? '#f87171' : '#f3e5ab',
          fillColor: first ? '#34d399' : last ? '#f87171' : '#d4af37',
          fillOpacity: .95, weight: 2
        }).addTo(map).bindPopup(fmtDate(points[index].recorded_at)
          + (points[index].accuracy ? ' · ±' + Math.round(points[index].accuracy) + 'm' : ''));
      });
      if (latlngs.length === 1) map.setView(latlngs[0], 14);
      else map.fitBounds(L.latLngBounds(latlngs).pad(0.25));
      setTimeout(function () { map.invalidateSize(); }, 250);
    }).catch(function () {
      emptyMap(node, LANG === 'ar' ? 'الخريطة مش متاحة دلوقتي، بس النقاط في الجدول تحت.'
                                   : 'The map could not load; the points are in the table below.');
    });
  }

  window.SG = { api: api, t: t, el: el, esc: esc, fmtDate: fmtDate, fmtTime: fmtTime,
    fmtRelative: fmtRelative, toast: toast, ask: ask, token: token, LANG: LANG,
    readQueue: readQueue, writeQueue: writeQueue, queuePoint: queuePoint, drawMap: drawMap };

  // ============================================================ SAFETY PAGE
  var state = { overview: null, config: null, points: [], cases: [], contacts: [], timer: null };
  var geo = { watch: null, state: 'unknown', lastFix: null };

  function geoLabel() {
    if (!navigator.geolocation) return t('Not supported by this browser');
    if (geo.state === 'granted') return t('Granted');
    if (geo.state === 'denied') return t('Denied');
    if (geo.state === 'unavailable') return t('Unavailable');
    return t('Not requested');
  }

  function updateQueuePill() {
    var pills = $('sg-map-pills');
    if (!pills) return;
    var count = readQueue().length;
    var existing = pills.querySelector('[data-queue]');
    if (existing) existing.remove();
    if (count) {
      var pill = el('span', 'badge warn', '<i class="fa-solid fa-cloud-arrow-up" aria-hidden="true"></i>'
        + esc(t('Queued updates') + ': ' + count));
      pill.setAttribute('data-queue', '1');
      pills.appendChild(pill);
    }
  }

  function flushQueue(sessionId) {
    var rows = readQueue();
    if (!rows.length || !sessionId) return Promise.resolve();
    var batch = rows.slice(0, 60);
    return api('/api/safety/locations', { method: 'POST', body: { points: batch } })
      .then(function (result) {
        if (result.ok) {
          writeQueue(readQueue().slice(batch.length));
          updateQueuePill();
        }
        return result;
      });
  }

  function startWatch() {
    if (!navigator.geolocation) { geo.state = 'unavailable'; return; }
    if (geo.watch !== null) return;
    geo.watch = navigator.geolocation.watchPosition(function (position) {
      geo.state = 'granted';
      geo.lastFix = position;
      queuePoint({
        client_event_id: 'p' + position.timestamp + '-' + Math.random().toString(36).slice(2, 8),
        lat: position.coords.latitude,
        lng: position.coords.longitude,
        accuracy: position.coords.accuracy,
        recorded_at: new Date(position.timestamp || Date.now()).toISOString(),
        source: 'device'
      });
      updateQueuePill();
      flushQueue(state.overview && state.overview.session && state.overview.session.id);
      renderMap();
    }, function (error) {
      geo.state = error && error.code === 1 ? 'denied' : 'unavailable';
      renderHero();
    }, { enableHighAccuracy: true, maximumAge: 15000, timeout: 25000 });
  }

  function stopWatch() {
    if (geo.watch !== null && navigator.geolocation) {
      navigator.geolocation.clearWatch(geo.watch);
      geo.watch = null;
    }
  }

  function stateOf(session) {
    if (!session) return 'none';
    if (session.status === 'active') return 'active';
    if (session.status === 'paused') return 'paused';
    return 'ended';
  }

  function renderHero() {
    var session = state.overview && state.overview.session;
    var loc = (state.overview && state.overview.location) || {};
    var kind = stateOf(session);
    var hero = $('sg-hero');
    if (hero) {
      hero.className = 'hero-status ' + kind;
      $('sg-state-label').textContent = session
        ? t(kind === 'active' ? 'Active' : kind === 'paused' ? 'Paused' : 'Ended')
        : t('Not started');
      $('sg-state-sub').textContent = session
        ? t('Opened') + ' ' + fmtDate(session.started_at)
        : t('Start a safety session, share your location only while you choose to, and ask our support team for help.');
    }
    var facts = $('sg-facts');
    if (!facts) return;
    facts.innerHTML = '';
    function fact(key, value, note, cls, icon) {
      var box = el('div', 'fact');
      box.innerHTML = '<div class="k"><i class="fa-solid ' + icon + '" aria-hidden="true"></i>' + esc(t(key)) + '</div>'
        + '<div class="v ' + (cls || '') + '">' + esc(value)
        + (note ? '<small>' + esc(note) + '</small>' : '') + '</div>';
      facts.appendChild(box);
    }
    fact('Last location update',
      loc.last_update_at ? fmtDate(loc.last_update_at) : t('No location received yet'),
      loc.stale ? t('Stale - current location unavailable') : (loc.last ? fmtRelative(loc.last_update_at) : ''),
      loc.stale ? 'warn' : '', 'fa-location-dot');
    fact('Location permission', geoLabel(), null, geo.state === 'denied' ? 'bad' : geo.state === 'granted' ? 'ok' : '', 'fa-satellite-dish');
    fact('Location sharing', session ? t(loc.sharing ? 'On' : 'Off') : t('Off'), null,
      loc.sharing ? 'ok' : 'warn', 'fa-share-nodes');
    var next = (state.overview && state.overview.checkin && state.overview.checkin.due_at)
      || (session && session.next_checkin_at) || null;
    fact('Next check-in', next ? fmtDate(next) : t('None yet'), next ? fmtRelative(next) : null, '', 'fa-circle-check');
    fact('Trusted contacts',
      (state.overview ? state.overview.trusted_contacts.total : 0) + ' / '
      + (state.overview ? state.overview.trusted_contacts.verified : 0), t('Verified'), '', 'fa-user-shield');
    fact('Open requests', String(state.overview ? state.overview.open_cases : 0), null,
      state.overview && state.overview.open_cases ? 'warn' : '', 'fa-folder-open');

    var actions = $('sg-session-actions');
    if (!actions) return;
    actions.innerHTML = '';
    if (!session || session.status === 'ended') {
      var start = el('button', 'btn', '<i class="fa-solid fa-shield-halved" aria-hidden="true"></i>'
        + '<span>' + esc(t('Start safety session')) + '</span>');
      start.type = 'button';
      start.onclick = startSession;
      actions.appendChild(start);
      return;
    }
    if (session.status === 'active') {
      var pause = el('button', 'btn ghost', '<i class="fa-solid fa-pause" aria-hidden="true"></i>'
        + '<span>' + esc(t('Pause sharing')) + '</span>');
      pause.type = 'button';
      pause.onclick = function () {
        api('/api/safety/session/pause', { method: 'POST', body: {} }).then(function (r) {
          if (r.ok) { stopWatch(); toast(t('Sharing paused.'), 'ok'); loadSafety(); }
          else inlineError(r.data.message || t('Something went wrong. Try again.'), loadSafety);
        });
      };
      actions.appendChild(pause);
    } else if (session.status === 'paused') {
      var resume = el('button', 'btn ghost', '<i class="fa-solid fa-play" aria-hidden="true"></i>'
        + '<span>' + esc(t('Resume sharing')) + '</span>');
      resume.type = 'button';
      resume.onclick = function () {
        api('/api/safety/session/resume', { method: 'POST', body: {} }).then(function (r) {
          if (r.ok) { toast(t('Sharing resumed.'), 'ok'); loadSafety(); }
          else inlineError(r.data.message || t('Something went wrong. Try again.'), loadSafety);
        });
      };
      actions.appendChild(resume);
    }
    var end = el('button', 'btn danger', '<i class="fa-solid fa-power-off" aria-hidden="true"></i>'
      + '<span>' + esc(t('End session')) + '</span>');
    end.type = 'button';
    end.onclick = function () {
      ask(t('End session'), [t('End this session? Location collection stops immediately.')], t('End session'), { danger: true })
        .then(function (yes) {
          if (!yes) return;
          api('/api/safety/session/end', { method: 'POST', body: { confirm: 'end' } }).then(function (r) {
            if (r.ok) { stopWatch(); toast(t('Session ended. Location collection stopped.'), 'ok'); loadSafety(); }
            else inlineError(r.data.message || t('Something went wrong. Try again.'), loadSafety);
          });
        });
    };
    actions.appendChild(end);
  }

  function startSession() {
    ask(t('Before you start'), [
      t('What is collected: your coordinates, the accuracy your device reports, and the time of each update - only while the session is active and sharing is on.'),
      t('Who sees it: you, and safety staff handling a case you opened and authorized. Every staff read is written to an access log.'),
      t('How long: 24 hours for location points, then they are deleted automatically.'),
      t('Stopping: pause or end the session at any time, or turn sharing off. You can also delete your history now.'),
      t('Background updates are limited by the browser and the phone: with the tab closed, the screen locked or the app in the background, updates can pause. A website cannot promise continuous background tracking.')
    ], t('I understand, start the session')).then(function (yes) {
      if (!yes) return;
      api('/api/safety/session/start', {
        method: 'POST',
        body: { consent_location: true, checkin_interval_min: 1, grace_minutes: 30, duration_hours: 8, escalation_enabled: true }
      }).then(function (r) {
        if (!r.ok) { inlineError(r.data.message || t('Something went wrong. Try again.'), startSession); return; }
        toast(t('Session started.'), 'ok');
        askGeo();
        loadSafety();
      });
    });
  }

  function askGeo() {
    if (!navigator.geolocation) { geo.state = 'unavailable'; return; }
    navigator.geolocation.getCurrentPosition(function () {
      geo.state = 'granted';
      startWatch();
      flushQueue(state.overview && state.overview.session && state.overview.session.id);
      renderHero();
    }, function (error) {
      geo.state = error && error.code === 1 ? 'denied' : 'unavailable';
      renderHero();
    }, { enableHighAccuracy: true, timeout: 20000 });
  }

  function renderMap() {
    var loc = (state.overview && state.overview.location) || {};
    var points = state.points.slice();
    if (geo.lastFix) {
      points.push({ lat: geo.lastFix.coords.latitude, lng: geo.lastFix.coords.longitude,
        accuracy: geo.lastFix.coords.accuracy, recorded_at: new Date().toISOString(), local: true });
    }
    var pills = $('sg-map-pills');
    if (pills) {
      pills.innerHTML = '';
      var badge = el('span', 'badge ' + (loc.stale ? 'warn' : loc.last ? 'ok' : ''),
        '<i class="fa-solid fa-clock" aria-hidden="true"></i>' + esc(
          loc.last_update_at ? t('Latest known location') + ': ' + fmtDate(loc.last_update_at) : t('No location received yet')));
      pills.appendChild(badge);
      if (loc.last && loc.last.accuracy) {
        pills.appendChild(el('span', 'badge', '<i class="fa-solid fa-bullseye" aria-hidden="true"></i>'
          + esc(t('Accuracy') + ': ±' + Math.round(loc.last.accuracy) + ' m')));
      }
      pills.appendChild(el('span', 'badge', '<i class="fa-solid fa-satellite-dish" aria-hidden="true"></i>'
        + esc(t('Location permission') + ': ' + geoLabel())));
      updateQueuePill();
    }
    var meta = $('sg-map-meta');
    if (meta) meta.textContent = loc.last_update_at ? fmtRelative(loc.last_update_at) : '';
    drawMap('sg-map', points);
  }

  function renderCheckin() {
    var session = state.overview && state.overview.session;
    var checkin = state.overview && state.overview.checkin;
    var card = $('sg-checkin-card');
    if (!card) return;
    card.innerHTML = '';
    if (!session || session.status === 'ended') {
      card.appendChild(el('div', 'empty', '<i class="fa-solid fa-circle-check" aria-hidden="true"></i><span>'
        + esc(t('No check-in scheduled')) + '</span>'));
      return;
    }
    var due = (checkin && checkin.due_at) || session.next_checkin_at;
    var status = checkin ? checkin.status : 'scheduled';
    var meta = $('sg-checkin-meta');
    if (meta) meta.textContent = due ? fmtDate(due) : '';

    var left = due ? new Date(due).getTime() - Date.now() : 0;
    var late = left < 0;
    card.appendChild(el('div', 'k', esc(t(status === 'pending' || status === 'reminded' ? 'Check-in due' : 'Next check-in'))));
    var count = el('div', 'countdown', late ? esc(t('Overdue')) : esc(countdownText(left)));
    count.style.color = late ? '#fecaca' : 'var(--gold-soft)';
    card.appendChild(count);
    card.appendChild(el('div', 'field-hint', esc(due ? fmtDate(due) + ' · ' + fmtRelative(due) : t('No check-in scheduled'))));

    var grace = (session.grace_minutes || 30) * 60000;
    var total = grace;
    var pct = late ? 100 : Math.max(0, Math.min(100, 100 - (left / total) * 100));
    var bar = el('div', 'progress' + (late ? ' late' : ''));
    var fill = el('i');
    fill.style.width = pct + '%';
    bar.appendChild(fill);
    card.appendChild(bar);
    card.appendChild(el('div', 'row', '<span class="badge ' + (status === 'reminded' ? 'warn' : status === 'missed' ? 'bad' : status === 'confirmed' ? 'ok' : '')
      + '"><i class="fa-solid fa-bell" aria-hidden="true"></i>' + esc(t('Reminder') + ': ' + status.replace(/_/g, ' ')) + '</span>'));

    if (status === 'pending' || status === 'reminded') {
      var ok = el('button', 'btn block', '<i class="fa-solid fa-check" aria-hidden="true"></i><span>'
        + esc(t("I'm safe")) + '</span>');
      ok.type = 'button';
      ok.style.marginTop = '14px';
      ok.onclick = function () {
        api('/api/safety/checkins/confirm', { method: 'POST', body: { checkin_id: checkin.id } })
          .then(function (r) {
            if (r.ok) { toast(t('Saved.'), 'ok'); loadSafety(); }
            else inlineError(r.data.message || t('Something went wrong. Try again.'), loadSafety);
          });
      };
      card.appendChild(ok);
    }
    if (checkin && checkin.case_ref) {
      var link = el('a', 'btn ghost sm', esc(t('Track it')));
      link.href = '/safety-case.html?ref=' + encodeURIComponent(checkin.case_ref);
      link.style.marginTop = '10px';
      card.appendChild(link);
    }
    card.appendChild(el('p', 'field-hint', esc(t('A missed check-in is not proof that something happened to you. It only tells our team to check in.'))));
  }

  function countdownText(ms) {
    var total = Math.max(0, Math.round(ms / 1000));
    var h = Math.floor(total / 3600);
    var m = Math.floor((total % 3600) / 60);
    var s = total % 60;
    var pad = function (n) { return n < 10 ? '0' + n : String(n); };
    return pad(h) + ':' + pad(m) + ':' + pad(s);
  }

  function renderTypes() {
    var box = $('sg-type-options');
    if (!box || box.children.length || !state.config) return;
    var types = state.config.request_types || {};
    var icons = {
      lost_destination: 'fa-location-question', transport: 'fa-bus', medical_info: 'fa-kit-medical',
      lost_belongings: 'fa-suitcase-rolling', language: 'fa-language', safety_concern: 'fa-shield-halved',
      other: 'fa-ellipsis'
    };
    Object.keys(types).forEach(function (key) {
      if (key === 'emergency') return;
      var btn = el('button', 'option', '<i class="fa-solid ' + (icons[key] || 'fa-circle-info') + '" aria-hidden="true"></i>'
        + '<span>' + esc(t(types[key])) + '</span>');
      btn.type = 'button';
      btn.setAttribute('aria-pressed', key === 'lost_destination' ? 'true' : 'false');
      btn.setAttribute('data-type', key);
      btn.onclick = function () {
        var all = box.querySelectorAll('.option');
        for (var i = 0; i < all.length; i++) all[i].setAttribute('aria-pressed', 'false');
        btn.setAttribute('aria-pressed', 'true');
      };
      box.appendChild(btn);
    });
  }

  function selectedType() {
    var on = document.querySelector('#sg-type-options .option[aria-pressed=true]');
    return on ? on.getAttribute('data-type') : 'other';
  }

  function sendRequest(type, description, emergency) {
    return api('/api/safety/cases', {
      method: 'POST',
      body: {
        type: type,
        description: description,
        share_latest_location: $('sg-share-latest') ? $('sg-share-latest').checked : false,
        share_history: $('sg-share-history') ? $('sg-share-history').checked : false
      }
    });
  }

  function renderRequestResult(data) {
    var box = $('sg-request-result');
    if (!box) return;
    box.innerHTML = '';
    var card = el('div', 'card flat');
    card.style.marginTop = '14px';
    card.appendChild(el('div', 'badge ' + (data.emergency ? 'bad' : 'ok'),
      '<i class="fa-solid fa-circle-check" aria-hidden="true"></i>'
      + esc(t(data.emergency ? 'Your emergency request is open' : 'Your request is open'))));
    var kv = el('div', 'kv');
    kv.style.marginTop = '12px';
    kv.appendChild(el('div', 'k', esc(t('Case reference'))));
    kv.appendChild(el('div', 'mono', esc(data.case.ref)));
    kv.appendChild(el('div', 'k', esc(t('Status'))));
    kv.appendChild(el('div', null, esc(t(data.case.status.replace(/_/g, ' ')))));
    card.appendChild(kv);
    if (data.emergency) {
      var warn = el('p', 'field-hint');
      warn.style.marginTop = '10px';
      warn.textContent = t('Not an emergency service: in immediate danger, call 122 (police), 123 (ambulance) or 126 (tourist police) first.');
      card.appendChild(warn);
    }
    var link = el('a', 'btn ghost sm', esc(t('Track it')));
    link.href = '/safety-case.html?ref=' + encodeURIComponent(data.case.ref);
    link.style.marginTop = '12px';
    card.appendChild(link);
    box.appendChild(card);
  }

  function renderHistory() {
    var points = state.points;
    var meta = $('sg-history-meta');
    if (meta) meta.textContent = points.length ? points.length + ' · ' + t('Last 24 hours') : '';
    var timeline = $('sg-timeline');
    if (timeline) {
      timeline.innerHTML = '';
      if (!points.length) {
        timeline.appendChild(el('div', 'empty', '<i class="fa-solid fa-clock-rotate-left" aria-hidden="true"></i><span>'
          + esc(t('No points recorded yet')) + '</span>'));
      } else {
        points.slice().reverse().forEach(function (point) {
          var item = el('div', 'tl-item');
          item.innerHTML = '<span class="t">' + esc(fmtTime(point.recorded_at)) + '</span>'
            + esc(point.lat.toFixed(5) + ', ' + point.lng.toFixed(5))
            + '<span class="s">' + esc(fmtDate(point.recorded_at)
              + (point.accuracy ? ' · ±' + Math.round(point.accuracy) + ' m' : '')) + '</span>';
          timeline.appendChild(item);
        });
      }
    }
    var gaps = $('sg-gaps');
    if (gaps) {
      gaps.innerHTML = '';
      var list = (state.overview && state.overview.gaps) || state.gaps || [];
      if (!list.length) gaps.appendChild(el('p', 'field-hint', esc(t('No gaps recorded.'))));
      list.forEach(function (gap) {
        gaps.appendChild(el('div', 'badge warn', '<i class="fa-solid fa-hourglass-half" aria-hidden="true"></i>'
          + esc(fmtTime(gap.from) + ' → ' + fmtTime(gap.to) + ' · ' + gap.minutes + ' ' + t('minutes'))));
      });
    }
    var tbody = $('sg-points-table');
    if (tbody) {
      tbody.innerHTML = '';
      if (!points.length) {
        var tr = el('tr');
        var td = el('td', null, esc(t('No points recorded yet')));
        td.colSpan = 3;
        tr.appendChild(td);
        tbody.appendChild(tr);
      }
      points.slice().reverse().slice(0, 60).forEach(function (point) {
        var tr = el('tr');
        tr.appendChild(el('td', 'mono', esc(fmtDate(point.recorded_at))));
        tr.appendChild(el('td', 'mono', esc(point.lat.toFixed(5) + ', ' + point.lng.toFixed(5))));
        tr.appendChild(el('td', 'mono', esc(point.accuracy ? '±' + Math.round(point.accuracy) + ' m' : '-')));
        tbody.appendChild(tr);
      });
    }
  }

  function renderCases() {
    var box = $('sg-cases');
    if (!box) return;
    box.innerHTML = '';
    var meta = $('sg-cases-meta');
    if (meta) meta.textContent = state.cases.length ? String(state.cases.length) : '';
    if (!state.cases.length) {
      box.appendChild(el('div', 'card', '<div class="empty"><i class="fa-solid fa-folder-open" aria-hidden="true"></i><span>'
        + esc(t('No requests yet.')) + '</span></div>'));
      return;
    }
    state.cases.forEach(function (row) {
      var card = el('a', 'case' + (row.priority === 'emergency' ? ' emergency' : ''));
      card.href = '/safety-case.html?ref=' + encodeURIComponent(row.ref);
      card.innerHTML = '<div class="top"><span class="ref">' + esc(row.ref) + '</span>'
        + badgeForStatus(row.status) + '</div>'
        + '<div class="type">' + esc(t(row.type_label)) + '</div>'
        + '<div class="when">' + esc(t('Updated') + ': ' + fmtDate(row.updated_at)
          + (row.unread ? ' · ' + row.unread + ' ' + t('Messages') : '')) + '</div>';
      box.appendChild(card);
    });
  }

  var STATUS_TONE = {
    new: 'info', pending_review: 'warn', assigned: 'gold', contacting: 'gold',
    awaiting_tourist: 'warn', in_progress: 'info', escalated: 'bad', resolved: 'ok', closed: ''
  };

  function badgeForStatus(status) {
    var tone = STATUS_TONE[status] || '';
    var icon = status === 'closed' || status === 'resolved' ? 'fa-circle-check'
      : status === 'escalated' ? 'fa-triangle-exclamation' : 'fa-circle-half-stroke';
    return '<span class="badge ' + tone + '"><i class="fa-solid ' + icon + '" aria-hidden="true"></i>'
      + esc(t(String(status || '').replace(/_/g, ' '))) + '</span>';
  }

  function renderContacts() {
    var box = $('sg-contacts');
    if (!box) return;
    box.innerHTML = '';
    if (!state.contacts.length) {
      box.appendChild(el('div', 'empty', '<i class="fa-solid fa-user-shield" aria-hidden="true"></i><span>'
        + esc(t('None yet')) + '</span>'));
    }
    state.contacts.forEach(function (row) {
      var item = el('div', 'case');
      item.style.cursor = 'default';
      item.innerHTML = '<div class="top"><span class="type">' + esc(row.name) + '</span>'
        + '<span class="badge">' + esc(t({
          verified: 'Verified', pending_verification: 'Pending verification',
          channel_unavailable: 'Channel unavailable', revoked: 'Revoked'
        }[row.status] || row.status)) + '</span></div>'
        + '<div class="when">' + esc(row.channel + ' · ' + row.value) + '</div>';
      var remove = el('button', 'btn danger sm', esc(t('Remove')));
      remove.type = 'button';
      remove.style.marginTop = '10px';
      remove.onclick = function () {
        api('/api/safety/contacts/' + row.id, { method: 'DELETE' }).then(function () { loadSafety(); });
      };
      item.appendChild(remove);
      box.appendChild(item);
    });
  }

  function renderPolicy() {
    var box = $('sg-policy');
    if (!box || !state.policy) return;
    box.innerHTML = '';
    ['collected', 'who', 'kept', 'stop'].forEach(function (key) {
      if (!state.policy[key]) return;
      var p = el('p', null, esc(state.policy[key]));
      p.style.margin = '0 0 8px';
      box.appendChild(p);
    });
  }

  function loadSafety() {
    var mount = $('sg-mount');
    api('/api/safety/overview').then(function (result) {
      if (result.status === 401) { needSignIn(mount); return; }
      if (!result.ok) { inlineError(result.data.message || t('Something went wrong. Try again.'), loadSafety); return; }
      clearError();
      state.overview = result.data;
      if (mount) mount.innerHTML = '';
      ['sg-overview-sec', 'sg-map-sec', 'sg-checkin-sec', 'sg-help-sec', 'sg-emergency-sec',
        'sg-history-sec', 'sg-cases-sec', 'sg-more-sec'].forEach(function (id) {
        var node = $(id);
        if (node) node.hidden = false;
      });
      renderHero();
      renderCheckin();
      renderMap();
      if (!state.config) {
        api('/api/safety/config').then(function (cfg) {
          if (cfg.ok) { state.config = cfg.data; renderTypes(); fillSchedule(); }
        });
      } else {
        fillSchedule();
      }
      api('/api/safety/locations').then(function (res) {
        if (!res.ok) return;
        state.points = res.data.points || [];
        state.gaps = res.data.gaps || [];
        renderHistory();
        renderMap();
      });
      api('/api/safety/cases').then(function (res) {
        if (!res.ok) return;
        state.cases = res.data.cases || [];
        renderCases();
      });
      api('/api/safety/contacts').then(function (res) {
        if (!res.ok) return;
        state.contacts = res.data.contacts || [];
        renderContacts();
      });
      api('/api/safety/consent').then(function (res) {
        if (!res.ok) return;
        state.policy = res.data.policy || null;
        renderPolicy();
      });
      var session = result.data.session;
      if (session && session.status === 'active') {
        if (geo.state === 'granted') startWatch();
        else if (geo.state === 'unknown' && navigator.permissions && navigator.permissions.query) {
          navigator.permissions.query({ name: 'geolocation' }).then(function (p) {
            geo.state = p.state === 'granted' ? 'granted' : p.state === 'denied' ? 'denied' : 'unknown';
            renderHero();
            if (p.state === 'granted') startWatch();
          }).catch(function () {});
        }
        flushQueue(session.id);
      } else {
        stopWatch();
      }
    });
  }

  function fillSchedule() {
    var cfg = state.config || {};
    var session = state.overview && state.overview.session;
    var interval = $('sg-interval');
    var grace = $('sg-grace');
    var duration = $('sg-duration');
    if (interval && !interval.options.length) {
      (cfg.intervals || [1, 2, 3, 4]).forEach(function (value) {
        var opt = el('option', null, value + ' ' + t(value === 1 ? 'hour' : 'hours'));
        opt.value = String(value * 60);
        interval.appendChild(opt);
      });
    }
    if (grace && !grace.options.length) {
      (cfg.grace_options || [15, 30, 60]).forEach(function (value) {
        var opt = el('option', null, value + ' ' + t('minutes'));
        opt.value = String(value);
        grace.appendChild(opt);
      });
    }
    if (duration && !duration.options.length) {
      (cfg.durations || [4, 8, 12, 24]).forEach(function (value) {
        var opt = el('option', null, value + ' ' + t('hours'));
        opt.value = String(value);
        duration.appendChild(opt);
      });
    }
    if (session) {
      if (interval) interval.value = String(session.checkin_interval_min || 60);
      if (grace) grace.value = String(session.grace_minutes || 30);
      if (duration) duration.value = String(session.duration_hours || 8);
      var esc0 = $('sg-escalate');
      if (esc0) esc0.checked = !!session.escalation_enabled;
    }
  }

  function bootSafety() {
    translate();
    if (!token()) { needSignIn($('sg-mount')); return; }
    var params = new URLSearchParams(location.search);
    var verify = params.get('verify_contact');
    if (verify) {
      api('/api/safety/contacts/verify', { method: 'POST', body: { token: verify } }).then(function (r) {
        toast(r.ok ? (LANG === 'ar' ? 'جهة الاتصال اتأكدت.' : 'Contact confirmed.')
          : (r.data.message || t('Something went wrong. Try again.')), r.ok ? 'ok' : 'err');
      });
    }
    loadSafety();
    setInterval(function () {
      if (!state.overview || !state.overview.session) return;
      renderCheckin();
      var session = state.overview.session;
      if (session.status === 'active') flushQueue(session.id);
    }, 30000);
    setInterval(function () { if (document.visibilityState === 'visible') loadSafety(); }, 90000);
    window.addEventListener('online', function () { toast(t('Live'), 'ok'); loadSafety(); });
    window.addEventListener('offline', function () { toast(t('Offline'), 'err'); });

    var save = $('sg-save-schedule');
    if (save) save.onclick = function () {
      api('/api/safety/session/settings', {
        method: 'POST',
        body: {
          checkin_interval_min: parseInt($('sg-interval').value, 10) / 60,
          grace_minutes: parseInt($('sg-grace').value, 10),
          escalation_enabled: $('sg-escalate').checked
        }
      }).then(function (r) {
        if (r.ok) { toast(t('Saved.'), 'ok'); loadSafety(); }
        else inlineError(r.data.message || t('Something went wrong. Try again.'), loadSafety);
      });
    };
    var enable = $('sg-enable-location');
    if (enable) enable.onclick = function () { askGeo(); };
    var refresh = $('sg-refresh');
    if (refresh) refresh.onclick = function () { loadSafety(); };
    var send = $('sg-send-request');
    if (send) send.onclick = function () {
      var description = ($('sg-desc').value || '').trim();
      if (description.length < 3) {
        inlineError(LANG === 'ar' ? 'اكتب باختصار إيه اللي حصل.' : 'Tell us briefly what happened.', null);
        return;
      }
      send.disabled = true;
      sendRequest(selectedType(), description, false).then(function (r) {
        send.disabled = false;
        if (!r.ok) { inlineError(r.data.message || t('Something went wrong. Try again.'), null); return; }
        $('sg-desc').value = '';
        renderRequestResult(r.data);
        toast(t('Your request is open'), 'ok');
        loadSafety();
      });
    };
    var emergency = $('sg-emergency-btn');
    if (emergency) emergency.onclick = function () {
      var description = ($('sg-desc').value || '').trim()
        || (LANG === 'ar' ? 'طلب مساعدة طوارئ من مركز الأمان.' : 'Emergency assistance requested from SafeGuard 360.');
      ask(t('Emergency assistance'), [
        t('Emergency requests reach the team immediately.'),
        t('Not an emergency service: in immediate danger, call 122 (police), 123 (ambulance) or 126 (tourist police) first.')
      ], t('Send emergency request'), { danger: true }).then(function (yes) {
        if (!yes) return;
        emergency.disabled = true;
        sendRequest('emergency', description, true).then(function (r) {
          emergency.disabled = false;
          if (!r.ok) { inlineError(r.data.message || t('Something went wrong. Try again.'), null); return; }
          renderRequestResult(r.data);
          toast(t('Your emergency request is open'), 'ok');
          loadSafety();
        });
      });
    };
    var add = $('sg-add-contact');
    if (add) add.onclick = function () {
      api('/api/safety/contacts', {
        method: 'POST',
        body: { name: ($('sg-c-name').value || '').trim(), channel: $('sg-c-channel').value, value: ($('sg-c-value').value || '').trim() }
      }).then(function (r) {
        if (!r.ok) { inlineError(r.data.message || t('Something went wrong. Try again.'), null); return; }
        toast(r.data.message || t('Saved.'), r.data.delivered ? 'ok' : 'info');
        $('sg-c-name').value = '';
        $('sg-c-value').value = '';
        loadSafety();
      });
    };
    var del = $('sg-delete-history');
    if (del) del.onclick = function () {
      ask(t('Your data'), [LANG === 'ar' ? 'تمسح كل نقاط موقعك دلوقتي؟' : 'Delete every stored location point now?'],
        t('Delete my location history now'), { danger: true }).then(function (yes) {
        if (!yes) return;
        api('/api/safety/locations', { method: 'DELETE' }).then(function (r) {
          if (r.ok) { toast(t('Deleted') + ' (' + r.data.deleted + ')', 'ok'); loadSafety(); }
        });
      });
    };
    var nav = document.querySelectorAll('.bottom-nav a');
    for (var i = 0; i < nav.length; i++) {
      nav[i].addEventListener('click', function () {
        for (var j = 0; j < nav.length; j++) nav[j].classList.remove('on');
        this.classList.add('on');
      });
    }
    if (nav.length) nav[0].classList.add('on');
  }

  // ============================================================== CASE PAGE
  function bootCase() {
    translate();
    var mount = $('sg-mount');
    if (!token()) { needSignIn(mount); return; }
    var ref = new URLSearchParams(location.search).get('ref');
    if (!ref) {
      mount.innerHTML = '<div class="card"><div class="empty"><i class="fa-solid fa-folder-open" aria-hidden="true"></i><span>'
        + esc(t('No case selected')) + '</span></div></div>';
      return;
    }
    function load() {
      api('/api/safety/cases/' + encodeURIComponent(ref)).then(function (r) {
        if (!r.ok) {
          mount.innerHTML = '<div class="card"><div class="error-box"><i class="fa-solid fa-lock"></i><div>'
            + esc(r.data.message || t('Not authorized')) + '</div></div></div>';
          return;
        }
        var row = r.data.case;
        var title = $('sg-case-title');
        if (title) title.textContent = row.ref + ' · ' + t(row.type_label);
        mount.innerHTML = '';

        var head = el('div', 'card');
        var top = el('div', 'detail-head');
        top.innerHTML = '<div><div class="row">' + badgeForStatus(row.status)
          + '<span class="badge ' + (row.priority === 'emergency' ? 'bad' : row.priority === 'high' ? 'warn' : '') + '">'
          + esc(t(row.priority === 'emergency' ? 'Emergency' : row.priority === 'high' ? 'High' : 'Normal')) + '</span></div>'
          + '<p class="field-hint" style="margin-top:8px">' + esc(row.description || '') + '</p></div>';
        head.appendChild(top);
        var kv = el('div', 'kv');
        [['Case reference', row.ref], ['Opened', fmtDate(row.created_at)], ['Updated', fmtDate(row.updated_at)],
          ['Support', row.assigned_username || '-']].forEach(function (pair) {
          kv.appendChild(el('div', 'k', esc(t(pair[0]))));
          kv.appendChild(el('div', 'mono', esc(pair[1])));
        });
        head.appendChild(kv);
        var shared = [];
        if (row.share_latest_location) shared.push(t('latest location'));
        if (row.share_history) shared.push(t('24-hour history'));
        head.appendChild(el('p', 'field-hint', esc(t('Shared with support') + ': '
          + (shared.length ? shared.join(' + ') : t('no location')))));
        mount.appendChild(head);

        var chatCard = el('div', 'card');
        chatCard.style.marginTop = '14px';
        chatCard.appendChild(el('div', 'sec-head', '<h2 style="font-size:15px"><i class="fa-solid fa-comments" aria-hidden="true"></i><span>'
          + esc(t('Messages')) + '</span></h2>'));
        var chat = el('div', 'chat');
        (row.messages || []).forEach(function (m) {
          var bubble = el('div', 'msg' + (m.from === 'agent' ? '' : ' mine'));
          bubble.textContent = m.body;
          bubble.appendChild(el('span', 'meta', esc((m.from === 'agent' ? t('Support') : t('You')) + ' · ' + fmtDate(m.at))));
          chat.appendChild(bubble);
        });
        if (!row.messages || !row.messages.length) {
          chat.appendChild(el('div', 'empty', '<i class="fa-solid fa-comment-dots" aria-hidden="true"></i><span>'
            + esc(t('No messages yet.')) + '</span>'));
        }
        chatCard.appendChild(chat);
        var input = el('textarea');
        input.placeholder = t('Write a message');
        input.style.marginTop = '12px';
        chatCard.appendChild(input);
        var send = el('button', 'btn', '<i class="fa-solid fa-paper-plane" aria-hidden="true"></i><span>' + esc(t('Send')) + '</span>');
        send.type = 'button';
        send.style.marginTop = '10px';
        send.onclick = function () {
          if (!input.value.trim()) return;
          api('/api/safety/cases/' + encodeURIComponent(ref) + '/messages', { method: 'POST', body: { body: input.value.trim() } })
            .then(function (res) {
              if (res.ok) { input.value = ''; load(); }
              else inlineError(res.data.message || t('Something went wrong. Try again.'), null);
            });
        };
        chatCard.appendChild(send);
        mount.appendChild(chatCard);

        var tl = el('div', 'card');
        tl.style.marginTop = '14px';
        tl.appendChild(el('div', 'sec-head', '<h2 style="font-size:15px"><i class="fa-solid fa-timeline" aria-hidden="true"></i><span>'
          + esc(t('Timeline')) + '</span></h2>'));
        var box = el('div', 'timeline');
        (row.events || []).forEach(function (event) {
          box.appendChild(el('div', 'tl-item', '<span class="t">' + esc(fmtTime(event.at)) + '</span>'
            + esc(String(event.kind).replace(/_/g, ' '))));
        });
        tl.appendChild(box);
        if (row.status === 'new' || row.status === 'pending_review') {
          var close = el('button', 'btn danger sm', esc(t('Close request')));
          close.type = 'button';
          close.style.marginTop = '12px';
          close.onclick = function () {
            ask(t('Close request'), [LANG === 'ar' ? 'تقفل الطلب ده؟' : 'Close this request?'], t('Close request'), { danger: true })
              .then(function (yes) {
                if (!yes) return;
                api('/api/safety/cases/' + encodeURIComponent(ref) + '/close', { method: 'POST', body: {} })
                  .then(function (res) { if (res.ok) load(); });
              });
          };
          tl.appendChild(close);
        }
        mount.appendChild(tl);
        api('/api/safety/cases/' + encodeURIComponent(ref) + '/read', { method: 'POST', body: {} });
      });
    }
    load();
  }

  // =============================================================== OPS PAGE
  var ops = { ref: null, role: null, status: '', priority: '', type: '', query: '', tab: 'conversation' };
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

  function setSys(ok, text) {
    var dot = $('sg-sys-dot');
    var label = $('sg-sys-text');
    if (dot) dot.className = 'dot' + (ok ? '' : ' stale');
    if (label) label.textContent = text;
  }

  function bootOps() {
    translate();
    var mount = $('sg-mount');
    if (!token()) { needSignIn(mount); return; }
    api('/api/safety/ops/summary').then(function (r) {
      if (r.status === 401) { needSignIn(mount); return; }
      if (r.status === 403) {
        mount.innerHTML = '<div class="card"><div class="empty"><i class="fa-solid fa-lock" aria-hidden="true"></i><span>'
          + esc(t('Staff only.')) + '</span></div></div>';
        setSys(false, t('Not authorized'));
        return;
      }
      if (!r.ok) { inlineError(r.data.message || t('Something went wrong. Try again.'), bootOps); setSys(false, t('Offline')); return; }
      ops.role = r.data.role;
      setSys(true, t('Live') + ' · ' + fmtTime(r.data.server_time));
      mount.innerHTML = '';

      var stats = el('div', 'stats');
      var counts = r.data.counts || {};
      [['Open cases', counts.open, 'fa-folder-open', false],
        ['Emergencies', counts.emergency, 'fa-tower-broadcast', true],
        ['New', counts.new, 'fa-sparkles', false],
        ['Missed check-ins', counts.missed_checkins, 'fa-circle-exclamation', false],
        ['Awaiting tourist', counts.awaiting_tourist, 'fa-comment-dots', false],
        ['Assigned to me', counts.assigned_to_me, 'fa-user-check', false],
        ['Resolved in 24h', counts.resolved_24h, 'fa-circle-check', false]
      ].forEach(function (item) {
        var box = el('div', 'stat' + (item[3] && item[1] ? ' alert' : ''));
        box.innerHTML = '<div class="k"><i class="fa-solid ' + item[2] + '" aria-hidden="true"></i>'
          + esc(t(item[0])) + '</div><div class="n">' + esc(String(item[1] == null ? 0 : item[1])) + '</div>';
        stats.appendChild(box);
      });
      mount.appendChild(stats);

      var grid = $('sg-ops-grid');
      if (grid) grid.hidden = false;

      var fStatus = $('sg-f-status');
      if (fStatus && !fStatus.options.length) {
        [['', 'All'], ['new', 'New'], ['pending_review', 'Pending review'], ['assigned', 'Assigned'],
          ['contacting', 'Contacting'], ['awaiting_tourist', 'Awaiting tourist'], ['in_progress', 'In progress'],
          ['escalated', 'Escalated'], ['resolved', 'Resolved'], ['closed', 'Closed']].forEach(function (pair) {
          var opt = el('option', null, esc(pair[0] === '' ? t('All') : t(pair[1])));
          opt.value = pair[0];
          fStatus.appendChild(opt);
        });
      }
      var fPriority = $('sg-f-priority');
      if (fPriority && !fPriority.options.length) {
        [['', 'All'], ['emergency', 'Emergency'], ['high', 'High'], ['normal', 'Normal']].forEach(function (pair) {
          var opt = el('option', null, esc(pair[0] === '' ? t('All') : t(pair[1])));
          opt.value = pair[0];
          fPriority.appendChild(opt);
        });
      }
      var fType = $('sg-f-type');
      if (fType && !fType.options.length) {
        var all = el('option', null, esc(t('All')));
        all.value = '';
        fType.appendChild(all);
        Object.keys(state.config && state.config.request_types || DEFAULT_TYPES).forEach(function (key) {
          var opt = el('option', null, esc(t((state.config && state.config.request_types || DEFAULT_TYPES)[key])));
          opt.value = key;
          fType.appendChild(opt);
        });
      }
      loadOpsCases();
    });
  }

  var DEFAULT_TYPES = {
    lost_destination: 'Lost or unable to find destination', transport: 'Transportation problem',
    medical_info: 'Medical assistance information', lost_belongings: 'Lost belongings',
    language: 'Communication or language problem', safety_concern: 'Safety concern',
    emergency: 'Emergency - immediate danger', other: 'Other'
  };

  function loadOpsCases() {
    var list = $('sg-ops-list');
    if (!list) return;
    list.innerHTML = '<div class="skel"></div><div class="skel" style="margin-top:8px"></div>';
    var q = [];
    if (ops.status) q.push('status=' + encodeURIComponent(ops.status));
    if (ops.priority) q.push('priority=' + encodeURIComponent(ops.priority));
    if (ops.query) q.push('ref=' + encodeURIComponent(ops.query));
    api('/api/safety/ops/cases' + (q.length ? '?' + q.join('&') : '')).then(function (r) {
      if (!r.ok) {
        list.innerHTML = '';
        var err = el('div', 'error-box');
        err.innerHTML = '<i class="fa-solid fa-triangle-exclamation"></i><div>' + esc(r.data.message || t('Something went wrong. Try again.')) + '</div>';
        list.appendChild(err);
        setSys(false, t('Offline'));
        return;
      }
      setSys(true, t('Live') + ' · ' + fmtTime(new Date().toISOString()));
      var rows = r.data.cases || [];
      if (ops.type) rows = rows.filter(function (row) { return row.type === ops.type; });
      var meta = $('sg-list-meta');
      if (meta) meta.textContent = String(rows.length);
      list.innerHTML = '';
      if (!rows.length) {
        list.appendChild(el('div', 'empty', '<i class="fa-solid fa-inbox" aria-hidden="true"></i><span>'
          + esc(t('No requests yet.')) + '</span>'));
        return;
      }
      rows.forEach(function (row) {
        var item = el('a', 'case' + (row.priority === 'emergency' ? ' emergency' : ''));
        item.href = '#';
        if (row.ref === ops.ref) item.style.borderColor = 'var(--gold)';
        item.innerHTML = '<div class="top"><span class="ref">' + esc(row.ref) + '</span>'
          + badgeForStatus(row.status) + '</div>'
          + '<div class="type">' + esc(t(row.type_label)) + '</div>'
          + '<div class="when">' + esc(fmtDate(row.created_at)
            + (row.assigned_username ? ' · ' + row.assigned_username : '')
            + (row.staff_unread ? ' · ' + row.staff_unread + ' ' + t('Messages') : '')) + '</div>';
        item.onclick = function (event) {
          event.preventDefault();
          ops.ref = row.ref;
          openOpsCase(row.ref);
          loadOpsCases();
        };
        list.appendChild(item);
      });
    });
  }

  function openOpsCase(ref) {
    var detail = $('sg-ops-detail');
    if (!detail) return;
    detail.innerHTML = '<div class="skel tall"></div>';
    api('/api/safety/ops/cases/' + encodeURIComponent(ref)).then(function (r) {
      if (!r.ok) {
        detail.innerHTML = '<div class="card"><div class="error-box"><i class="fa-solid fa-lock"></i><div>'
          + esc(r.data.message || t('Not authorized')) + '</div></div></div>';
        return;
      }
      var data = r.data;
      var row = data.case;
      detail.innerHTML = '';
      var card = el('div', 'card');
      var head = el('div', 'detail-head');
      head.innerHTML = '<div><div class="row" style="gap:6px">'
        + (row.priority === 'emergency' ? '<span class="flag"><i class="fa-solid fa-tower-broadcast" aria-hidden="true"></i>'
          + esc(t('Emergency')) + '</span>' : '')
        + badgeForStatus(row.status)
        + '<span class="badge ' + (row.priority === 'high' ? 'warn' : '') + '">'
        + esc(t(row.priority === 'emergency' ? 'Emergency' : row.priority === 'high' ? 'High' : 'Normal')) + '</span></div>'
        + '<h2 style="margin-top:8px">' + esc(row.ref + ' · ' + t(row.type_label)) + '</h2></div>';
      card.appendChild(head);

      var kv = el('div', 'kv');
      [['Opened', fmtDate(row.created_at)], ['Updated', fmtDate(row.updated_at)],
        ['Tourist', (data.tourist && data.tourist.username) || '-'],
        ['Country', (data.tourist && data.tourist.country) || '-'],
        ['Support', row.assigned_username || '-']].forEach(function (pair) {
        kv.appendChild(el('div', 'k', esc(t(pair[0]))));
        kv.appendChild(el('div', 'mono', esc(pair[1])));
      });
      card.appendChild(kv);
      card.appendChild(el('p', 'field-hint', esc(row.description || '')));

      var actions = el('div', 'row');
      actions.style.margin = '12px 0';
      var assign = el('button', 'btn quiet sm', '<i class="fa-solid fa-user-check" aria-hidden="true"></i>'
        + '<span>' + esc(t('Assign to me')) + '</span>');
      assign.type = 'button';
      assign.onclick = function () {
        api('/api/safety/ops/cases/' + ref + '/assign', { method: 'POST', body: {} }).then(function (res) {
          if (res.ok) { openOpsCase(ref); loadOpsCases(); }
          else inlineError(res.data.message || t('Something went wrong. Try again.'), null);
        });
      };
      actions.appendChild(assign);
      (NEXT_STATUS[row.status] || []).forEach(function (next) {
        var btn = el('button', 'btn sm ' + (next === 'closed' ? 'danger' : 'ghost'), esc(t(next.replace(/_/g, ' '))));
        btn.type = 'button';
        btn.onclick = function () {
          api('/api/safety/ops/cases/' + ref + '/status', { method: 'POST', body: { status: next } }).then(function (res) {
            if (res.ok) { toast(t('Saved.'), 'ok'); openOpsCase(ref); loadOpsCases(); }
            else inlineError(res.data.message || t('Something went wrong. Try again.'), null);
          });
        };
        actions.appendChild(btn);
      });
      card.appendChild(actions);

      var tabs = el('div', 'tabs');
      [['conversation', 'Conversation', 'fa-comments'], ['notes', 'Internal notes', 'fa-note-sticky'],
        ['timeline', 'Timeline', 'fa-timeline'], ['location', 'Location', 'fa-map-location-dot']
      ].forEach(function (item) {
        var tab = el('button', 'tab', '<i class="fa-solid ' + item[2] + '" aria-hidden="true"></i> '
          + esc(t(item[1])));
        tab.type = 'button';
        tab.setAttribute('role', 'tab');
        tab.setAttribute('aria-selected', ops.tab === item[0] ? 'true' : 'false');
        tab.onclick = function () {
          ops.tab = item[0];
          var all = tabs.querySelectorAll('.tab');
          for (var i = 0; i < all.length; i++) all[i].setAttribute('aria-selected', 'false');
          tab.setAttribute('aria-selected', 'true');
          showPanel(item[0]);
        };
        tabs.appendChild(tab);
      });
      card.appendChild(tabs);

      var panels = {};
      function panel(name) {
        var node = el('div', 'panel');
        node.setAttribute('data-panel', name);
        panels[name] = node;
        card.appendChild(node);
        return node;
      }
      function showPanel(name) {
        Object.keys(panels).forEach(function (key) { panels[key].hidden = key !== name; });
      }

      // conversation
      var chatPanel = panel('conversation');
      var chat = el('div', 'chat');
      (row.messages || []).forEach(function (m) {
        var bubble = el('div', 'msg' + (m.from === 'agent' ? ' mine' : ''));
        bubble.textContent = m.body;
        bubble.appendChild(el('span', 'meta', esc((m.from === 'agent' ? t('Support') : t('Tourist')) + ' · ' + fmtDate(m.at))));
        chat.appendChild(bubble);
      });
      if (!row.messages || !row.messages.length) {
        chat.appendChild(el('div', 'empty', '<i class="fa-solid fa-comment-dots" aria-hidden="true"></i><span>'
          + esc(t('No messages yet.')) + '</span>'));
      }
      chatPanel.appendChild(chat);
      var reply = el('textarea');
      reply.placeholder = t('Write a message');
      reply.style.marginTop = '10px';
      chatPanel.appendChild(reply);
      var send = el('button', 'btn sm', '<i class="fa-solid fa-paper-plane" aria-hidden="true"></i><span>' + esc(t('Send')) + '</span>');
      send.type = 'button';
      send.style.marginTop = '8px';
      send.onclick = function () {
        if (!reply.value.trim()) return;
        api('/api/safety/ops/cases/' + ref + '/messages', { method: 'POST', body: { body: reply.value.trim() } })
          .then(function (res) { if (res.ok) openOpsCase(ref); });
      };
      chatPanel.appendChild(send);

      // internal notes
      var notePanel = panel('notes');
      notePanel.appendChild(el('p', 'field-hint', esc(t('Internal notes (never shown to the tourist)'))));
      (data.notes || []).forEach(function (note) {
        var box = el('div', 'note');
        box.innerHTML = '<span class="who">' + esc(note.author + ' · ' + fmtDate(note.at)) + '</span>' + esc(note.body);
        notePanel.appendChild(box);
      });
      var noteInput = el('textarea');
      noteInput.placeholder = t('Add note');
      noteInput.style.marginTop = '10px';
      notePanel.appendChild(noteInput);
      var noteBtn = el('button', 'btn quiet sm', esc(t('Add note')));
      noteBtn.type = 'button';
      noteBtn.style.marginTop = '8px';
      noteBtn.onclick = function () {
        if (!noteInput.value.trim()) return;
        api('/api/safety/ops/cases/' + ref + '/notes', { method: 'POST', body: { body: noteInput.value.trim() } })
          .then(function (res) { if (res.ok) openOpsCase(ref); });
      };
      notePanel.appendChild(noteBtn);

      // timeline + summary
      var tlPanel = panel('timeline');
      var sumBtn = el('button', 'btn quiet sm', '<i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i>'
        + '<span>' + esc(t('Case summary')) + '</span>');
      sumBtn.type = 'button';
      tlPanel.appendChild(sumBtn);
      var sumBox = el('div');
      sumBox.style.marginTop = '10px';
      tlPanel.appendChild(sumBox);
      sumBtn.onclick = function () {
        api('/api/safety/ops/cases/' + ref + '/summary').then(function (res) {
          if (!res.ok) return;
          sumBox.innerHTML = '<p class="field-hint">' + esc(t('Rule-based summary, built from the case rows only.')) + '</p>';
          res.data.lines.forEach(function (line) {
            sumBox.appendChild(el('div', 'note', esc(line)));
          });
        });
      };
      var tl = el('div', 'timeline');
      tl.style.marginTop = '12px';
      (data.events || []).forEach(function (event) {
        tl.appendChild(el('div', 'tl-item', '<span class="t">' + esc(fmtTime(event.at)) + '</span>'
          + esc(String(event.kind).replace(/_/g, ' '))
          + (event.actor ? '<span class="s">' + esc(event.actor) + '</span>' : '')));
      });
      tlPanel.appendChild(tl);

      // location
      var locPanel = panel('location');
      if (data.authorized_locations && data.authorized_locations.latest) {
        locPanel.appendChild(el('p', 'field-hint', esc(t('Latest known location') + ': '
          + fmtDate(data.authorized_locations.latest.recorded_at))));
        var mapBox = el('div', 'map-wrap');
        var mapInner = el('div');
        mapInner.id = 'sg-ops-map';
        mapBox.appendChild(mapInner);
        locPanel.appendChild(mapBox);
        var points = data.authorized_locations.history && data.authorized_locations.history.length
          ? data.authorized_locations.history : [data.authorized_locations.latest];
        setTimeout(function () { drawMap('sg-ops-map', points); }, 40);
        if (data.authorized_locations.gaps && data.authorized_locations.gaps.length) {
          locPanel.appendChild(el('div', 'badge warn', esc(t('Gaps in the route') + ': '
            + data.authorized_locations.gaps.map(function (g) { return g.minutes + 'm'; }).join(', '))));
        }
        if (data.checkins && data.checkins.length) {
          var ci = el('div', 'table-scroll');
          ci.style.marginTop = '12px';
          var table = el('table');
          table.innerHTML = '<thead><tr><th>' + esc(t('Status')) + '</th><th>' + esc(t('Time'))
            + '</th><th>' + esc(t('Updated')) + '</th></tr></thead>';
          var body = el('tbody');
          data.checkins.slice(0, 10).forEach(function (c) {
            var tr = el('tr');
            tr.appendChild(el('td', null, esc(c.status)));
            tr.appendChild(el('td', 'mono', esc(fmtDate(c.due_at))));
            tr.appendChild(el('td', 'mono', esc(fmtDate(c.confirmed_at))));
            body.appendChild(tr);
          });
          table.appendChild(body);
          ci.appendChild(table);
          locPanel.appendChild(ci);
        }
      } else {
        locPanel.appendChild(el('div', 'empty', '<i class="fa-solid fa-lock" aria-hidden="true"></i><span>'
          + esc(t('The tourist did not authorize location for this case.')) + '</span>'));
      }

      showPanel(ops.tab);
      detail.appendChild(card);
    });
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    if (PAGE === 'ops') bootOps();
    else if (PAGE === 'case') bootCase();
    else bootSafety();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
