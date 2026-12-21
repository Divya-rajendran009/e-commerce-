const BLOCKED = 'Location is blocked for this site. Allow location for Pandiyan Stores in your browser or phone settings, then try again. You can also just type your address.'

export function locationErrorMessage(error) {
  if (error?.code === 1) return BLOCKED
  if (error?.code === 3) return 'Finding your location took too long. Move near a window or outdoors and try again, or type your address.'
  return 'We couldn’t find your location. Turn on location (GPS) on your phone and try again, or type your address.'
}

// Asks the browser for permission if needed, then resolves to { latitude, longitude, accuracy }.
export function getCurrentLocation(geolocation = globalThis.navigator?.geolocation) {
  return new Promise((resolve, reject) => {
    if (!geolocation) { reject(new Error('This device can’t share its location. Please type your address.')); return }
    geolocation.getCurrentPosition(
      ({ coords }) => resolve({ latitude: coords.latitude.toFixed(6), longitude: coords.longitude.toFixed(6), accuracy: Math.round(coords.accuracy) }),
      (error) => reject(new Error(locationErrorMessage(error))),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
    )
  })
}

export const hasLocation = (place) => place?.latitude != null && place?.latitude !== '' && place?.longitude != null && place?.longitude !== ''
export const mapLink = ({ latitude, longitude }) => `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${latitude},${longitude}`)}`

// One line of text for the order, from the separate boxes the customer filled in.
export const joinAddress = (parts) => parts.map((part) => (part || '').trim()).filter(Boolean).join(', ')

// The street is only a guess when the phone isn't sure where it is, so leave it out then.
export const streetAndArea = (address, accuracy) => joinAddress([accuracy > 200 ? '' : address.street, address.area]).slice(0, 120)

// True only when the customer already allowed location, so nothing pops up unasked.
export async function locationAlreadyAllowed(permissions = globalThis.navigator?.permissions) {
  try { return (await permissions.query({ name: 'geolocation' })).state === 'granted' } catch { return false }
}
