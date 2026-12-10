const statusText = document.querySelector('#status');
const enable = document.querySelector('#enable');
const test = document.querySelector('#test');
const codeInput = document.querySelector('#code');

let setup;
let subscription;
let enrolledCode;

function withTimeout(promise, message) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(message)), 20000);
  });
  return Promise.race([promise, deadline]).finally(() => clearTimeout(timer));
}

async function prepare() {
  if (!navigator.serviceWorker || !('PushManager' in window) || !('Notification' in window)) {
    throw new Error('This browser tab cannot receive push alerts. On iPhone, open Stock Alerts from its Home Screen icon.');
  }
  await navigator.serviceWorker.register('/alerts/sw.js');
  const registration = await navigator.serviceWorker.ready;
  const response = await fetch('key', {cache: 'no-store'});
  if (!response.ok) throw new Error('The alert service is unavailable. Reload the app and try again.');
  const {key} = await response.json();
  const applicationServerKey = Uint8Array.from(
    atob(key.replace(/-/g, '+').replace(/_/g, '/')), char => char.charCodeAt(0)
  );
  return {registration, applicationServerKey, existing: await registration.pushManager.getSubscription()};
}

async function post(path, code) {
  const result = await withTimeout(fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({code, subscription})
  }), 'The alert service took too long to respond. Try again.');
  if (result.status === 403) throw new Error('Check the enrollment code and try again.');
  if (result.status === 429) throw new Error('Wait 30 seconds before sending another test.');
  if (!result.ok) throw new Error('The alert service returned HTTP ' + result.status + '.');
}

enable.onclick = async () => {
  const code = codeInput.value.trim();
  if (!code) {
    statusText.textContent = 'Enter your enrollment code first.';
    codeInput.focus();
    return;
  }
  if (!setup) {
    statusText.textContent = 'Push setup is still loading. Try again when the app is ready.';
    return;
  }
  enable.disabled = true;
  test.disabled = true;
  statusText.textContent = 'Enabling alerts. If your device asks for permission, tap Allow.';
  try {
    if (Notification.permission === 'denied') {
      throw new Error('Notifications are blocked. Allow notifications for Stock Alerts in your device settings, then try again.');
    }
    // Start subscribe inside the tap handler so Safari can open its permission prompt.
    subscription = setup.existing || await withTimeout(
      setup.registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: setup.applicationServerKey}),
      'No subscription was created. Check for a permission prompt and tap Enable alerts again.'
    );
    setup.existing = subscription;
    await post('subscribe', code);
    enrolledCode = code;
    statusText.textContent = 'Alerts enabled on this device. Tap Send test notification.';
    test.disabled = false;
  } catch (error) {
    statusText.textContent = error.name === 'NotAllowedError'
      ? 'Notifications were not allowed. Check your notification settings and try again.'
      : error.message;
  } finally {
    enable.disabled = false;
  }
};

test.onclick = async () => {
  test.disabled = true;
  statusText.textContent = 'Sending a test notification…';
  try {
    await post('test', enrolledCode);
    statusText.textContent = 'Test sent. Check this device’s notifications.';
  } catch (error) {
    statusText.textContent = error.message;
  } finally {
    test.disabled = false;
  }
};

withTimeout(prepare(), 'Push setup timed out. Close and reopen the app, then try again.')
  .then(result => {
    setup = result;
    enable.disabled = false;
    statusText.textContent = 'Enter your enrollment code and tap Enable alerts.';
  })
  .catch(error => { statusText.textContent = error.message; });
