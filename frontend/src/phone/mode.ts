// Phone access (brief section 5.6): whether this page came from the phone server. Set once when the app starts, before
// any screen renders; the phone gets the simple parts of the app and no Settings, deleting or computer folders.
let phone = false;

export function setPhoneMode(on: boolean): void {
  phone = on;
}

export function onPhone(): boolean {
  return phone;
}

/** A name for the device list on the computer, from what the browser says about itself. */
export function deviceName(ua: string = navigator.userAgent): string {
  if (/iPhone/.test(ua)) return "iPhone";
  if (/iPad/.test(ua) || (/Macintosh/.test(ua) && /Mobile/.test(ua))) return "iPad";
  const android = ua.match(/Android[^;)]*;\s*([^;)]+?)(?:\sBuild|\)|;)/);
  if (android && android[1] && !/^(wv|Linux|K)$/.test(android[1].trim())) return android[1].trim().slice(0, 40);
  if (/Android/.test(ua)) return "Android phone";
  return "Phone";
}
