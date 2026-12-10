const statusText = document.querySelector('#status');
const enable = document.querySelector('#enable');
const test = document.querySelector('#test');
let subscription;
const registration = navigator.serviceWorker && navigator.serviceWorker.register('/alerts/sw.js');

async function post(path) {
  const result = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({code: document.querySelector('#code').value.trim(), subscription})
  });
  if (!result.ok) throw new Error(result.status === 403 ? 'Check the enrollment code.' : 'Request failed (' + result.status + ').');
}
enable.onclick = async () => {
  if (!registration || !('PushManager' in window) || !('Notification' in window)) {
    statusText.textContent = 'Push is unavailable in this browser. If you are using iPhone, open the app from your Home Screen.';
    return;
  }
  try {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') throw new Error('Allow notifications to enable alerts.');
    await registration;
    const ready = await navigator.serviceWorker.ready;
    const {key} = await (await fetch('key')).json();
    const bytes = Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
    subscription = await ready.pushManager.getSubscription() ||
      await ready.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: bytes});
    await post('subscribe');
    statusText.textContent = 'Alerts enabled on this device.';
    test.disabled = false;
  } catch (error) { statusText.textContent = error.message; }
};
test.onclick = async () => {
  try {
    await post('test');
    statusText.textContent = 'Test sent. Check this device’s notifications.';
  } catch (error) { statusText.textContent = error.message; }
};
