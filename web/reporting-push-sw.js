/* Each notification type uses its own subscription scope. The SHE report scope also carries the
   8am Safety Calendar digest, which opens the calendar on that day. */
const floodScope = Boolean(self.registration.scope) && new URL(self.registration.scope).pathname === '/flood-push/';
const CALENDAR = /^\/#\/safety-calendar(?:\?date=20\d{2}-\d{2}-\d{2})?$/;
/* /calendar-push/ carries Safety Calendar notices for people added to an event. */
const calendarScope = Boolean(self.registration.scope) && new URL(self.registration.scope).pathname === '/calendar-push/';
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('push', event => {
  let payload = {};
  try { payload = event.data?.json() || {}; } catch { /* Show a generic report alert. */ }
  const id = Number(payload.report_id);
  const reportUrl = Number.isSafeInteger(id) && id > 0 ? '/#/reporting-inbox/' + id : '/#/reporting-inbox';
  const url = floodScope ? '/#/flood-alert' : CALENDAR.test(payload.url || '') ? payload.url : calendarScope ? '/#/safety-calendar' : reportUrl;
  event.waitUntil(self.registration.showNotification(payload.title || (floodScope ? 'Flood detected' : calendarScope ? 'Safety Calendar' : 'New Report to SHE'), {
    body: payload.body || (floodScope ? 'Open SHE Digital to view the flood alert.' : calendarScope ? 'Open SHE Digital to see your events.' : 'A new report is waiting in the SHE inbox.'),
    icon: '/icons/icon-192.png', badge: '/icons/icon-192.png',
    tag: payload.tag || (floodScope ? 'she-flood' : 'she-report'), data: {url}
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const path = event.notification.data?.url;
  const reportPath = /^\/#\/reporting-inbox(?:\/\d+)?$/.test(path || '') || CALENDAR.test(path || '') ? path : calendarScope ? '/#/safety-calendar' : '/#/reporting-inbox';
  const url = new URL(floodScope ? '/#/flood-alert' : reportPath, self.location.origin).href;
  event.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(async clients => {
    for (const client of clients) {
      if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
        await client.navigate(url); return client.focus();
      }
    }
    return self.clients.openWindow(url);
  }));
});
