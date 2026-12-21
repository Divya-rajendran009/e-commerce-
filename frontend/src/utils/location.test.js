import { expect, it } from 'vitest'
import { getCurrentLocation, hasLocation, joinAddress, locationAlreadyAllowed, mapLink, streetAndArea } from './location'

const found = { getCurrentPosition: (ok) => ok({ coords: { latitude: 10.01049712, longitude: 77.4768223, accuracy: 12.4 } }) }
const failing = (code) => ({ getCurrentPosition: (_ok, fail) => fail({ code }) })

it('returns coordinates in the form the API stores', async () => {
  expect(await getCurrentLocation(found)).toEqual({ latitude: '10.010497', longitude: '77.476822', accuracy: 12 })
})

it('explains what to do when location is blocked, off, slow or missing', async () => {
  await expect(getCurrentLocation(failing(1))).rejects.toThrow('blocked')
  await expect(getCurrentLocation(failing(2))).rejects.toThrow('Turn on location')
  await expect(getCurrentLocation(failing(3))).rejects.toThrow('too long')
  await expect(getCurrentLocation(null)).rejects.toThrow('type your address')
})

it('links to the pin only when both coordinates exist', () => {
  expect(hasLocation({ latitude: '10.010497', longitude: null })).toBe(false)
  expect(hasLocation({ latitude: '10.010497', longitude: '77.476822' })).toBe(true)
  expect(mapLink({ latitude: '10.010497', longitude: '77.476822' })).toBe('https://www.google.com/maps/search/?api=1&query=10.010497%2C77.476822')
})

it('builds one address line and skips blanks', () => {
  expect(joinAddress(['12B ', '', null, 'Madurai Road', 'Theni'])).toBe('12B, Madurai Road, Theni')
})

it('leaves the street out when the location is only approximate', () => {
  const address = { street: 'Madurai Road', area: 'Bangalamedu' }
  expect(streetAndArea(address, 20)).toBe('Madurai Road, Bangalamedu')
  expect(streetAndArea(address, 900)).toBe('Bangalamedu')
})

it('only counts location as allowed when the customer said yes before', async () => {
  const answer = (state) => ({ query: async () => ({ state }) })
  expect(await locationAlreadyAllowed(answer('granted'))).toBe(true)
  expect(await locationAlreadyAllowed(answer('prompt'))).toBe(false)
  expect(await locationAlreadyAllowed(undefined)).toBe(false)
})
