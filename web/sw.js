self.addEventListener('push', event => {
  const alert = event.data.json();
  event.waitUntil(self.registration.showNotification(alert.title, {
    body: alert.body, icon: '/alerts/icon.svg', tag: 'stock-' + alert.id,
    data: {url: alert.url}
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const url = new URL(event.notification.data.url, self.location.origin);
  if (url.protocol === 'https:') event.waitUntil(self.clients.openWindow(url.href));
});
