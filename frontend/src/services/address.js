import api from './api'
import { getCurrentLocation } from '../utils/location'

// Finds where the customer is and the address there. The address is null when it can't be looked up;
// the map pin still works and the customer types the address.
export async function findMyAddress() {
  const place = await getCurrentLocation()
  try {
    const { data } = await api.post('/address-lookup/', { latitude: place.latitude, longitude: place.longitude }, { timeout: 10000 })
    return { place, address: data?.found ? data : null }
  } catch { return { place, address: null } }
}
