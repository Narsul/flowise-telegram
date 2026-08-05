import aiohttp
import asyncio
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from models import SessionLocal, FlightSearch, FoundFlight, User

logger = logging.getLogger(__name__)


class RyanairAPI:
    BASE_URL = "https://www.ryanair.com"

    async def search_flights(
        self,
        departure_code: str,
        arrival_code: str,
        outbound_date: str,
        return_date: Optional[str] = None,
    ) -> List[Dict]:
        """Search flights on Ryanair API."""
        try:
            async with aiohttp.ClientSession() as session:
                # Ryanair API endpoint
                url = f"{self.BASE_URL}/api/booking/v4/en-gb/availability"

                params = {
                    "departures[]": departure_code,
                    "arrivals[]": arrival_code,
                    "outboundDates[]": outbound_date,
                    "market": "en-gb",
                }

                if return_date:
                    params["inboundDates[]"] = return_date

                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                }

                async with session.get(url, params=params, headers=headers, timeout=30) as response:
                    if response.status == 200:
                        data = await response.json()
                        return self._parse_ryanair_response(data, departure_code, arrival_code)
                    else:
                        logger.error(f"Ryanair API error: {response.status}")
                        return []
        except Exception as e:
            logger.error(f"Error fetching Ryanair flights: {e}")
            return []

    def _parse_ryanair_response(self, data: Dict, dep_code: str, arr_code: str) -> List[Dict]:
        """Parse Ryanair API response."""
        flights = []
        try:
            trips = data.get("trips", [])
            for trip in trips:
                for route in trip.get("routes", []):
                    for flight in route.get("flights", []):
                        flights.append({
                            "airline": "Ryanair",
                            "departure_code": dep_code,
                            "arrival_code": arr_code,
                            "departure_time": flight.get("departureTime"),
                            "arrival_time": flight.get("arrivalTime"),
                            "price": flight.get("price", {}).get("totalPrice", 999),
                            "currency": flight.get("price", {}).get("currencyCode", "EUR"),
                            "booking_url": f"https://www.ryanair.com/en/book/{dep_code}/{arr_code}",
                        })
        except Exception as e:
            logger.error(f"Error parsing Ryanair response: {e}")
        return flights


class WizzAirAPI:
    BASE_URL = "https://be.wizz.com/api"

    async def search_flights(
        self,
        departure_code: str,
        arrival_code: str,
        outbound_date: str,
        return_date: Optional[str] = None,
    ) -> List[Dict]:
        """Search flights on Wizz Air API."""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self.BASE_URL}/search/v4/search"

                payload = {
                    "outboundDate": outbound_date,
                    "departureStationCode": departure_code,
                    "arrivalStationCode": arrival_code,
                    "isFlexibleDateSearch": False,
                    "numPassengers": 1,
                    "searchId": "",
                }

                if return_date:
                    payload["returnDate"] = return_date

                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Content-Type": "application/json",
                }

                async with session.post(url, json=payload, headers=headers, timeout=30) as response:
                    if response.status == 200:
                        data = await response.json()
                        return self._parse_wizz_response(data, departure_code, arrival_code)
                    else:
                        logger.error(f"Wizz Air API error: {response.status}")
                        return []
        except Exception as e:
            logger.error(f"Error fetching Wizz Air flights: {e}")
            return []

    def _parse_wizz_response(self, data: Dict, dep_code: str, arr_code: str) -> List[Dict]:
        """Parse Wizz Air API response."""
        flights = []
        try:
            results = data.get("outbound", [])
            for flight in results:
                flights.append({
                    "airline": "Wizz Air",
                    "departure_code": dep_code,
                    "arrival_code": arr_code,
                    "departure_time": flight.get("departureTime"),
                    "arrival_time": flight.get("arrivalTime"),
                    "price": flight.get("price", {}).get("amount", 999),
                    "currency": flight.get("price", {}).get("currencyCode", "EUR"),
                    "booking_url": f"https://wizzair.com/en-gb",
                })
        except Exception as e:
            logger.error(f"Error parsing Wizz Air response: {e}")
        return flights


class FlightMonitor:
    def __init__(self):
        self.ryanair_api = RyanairAPI()
        self.wizz_air_api = WizzAirAPI()

    async def monitor_searches(self) -> Dict[int, List[Dict]]:
        """Monitor all active flight searches and return new cheap flights."""
        db = SessionLocal()
        try:
            # Get all active searches
            active_searches = db.query(FlightSearch).filter(FlightSearch.is_active == True).all()

            new_flights_by_user = {}

            for search in active_searches:
                flights = await self._search_flights(
                    search.departure_code,
                    search.arrival_code,
                    search.outbound_date,
                    search.return_date,
                    search.airlines.split(","),
                )

                # Filter flights by price
                cheap_flights = [f for f in flights if f["price"] <= search.max_price]

                # Save new flights and collect for notification
                for flight in cheap_flights:
                    # Check if flight already exists
                    existing = db.query(FoundFlight).filter(
                        FoundFlight.search_id == search.id,
                        FoundFlight.airline == flight["airline"],
                        FoundFlight.departure_time == flight["departure_time"],
                    ).first()

                    if not existing:
                        found_flight = FoundFlight(
                            user_id=search.user_id,
                            search_id=search.id,
                            airline=flight["airline"],
                            departure_code=flight["departure_code"],
                            arrival_code=flight["arrival_code"],
                            departure_time=flight["departure_time"],
                            arrival_time=flight["arrival_time"],
                            price=flight["price"],
                            currency=flight["currency"],
                            booking_url=flight["booking_url"],
                        )
                        db.add(found_flight)

                        if search.user_id not in new_flights_by_user:
                            new_flights_by_user[search.user_id] = []
                        new_flights_by_user[search.user_id].append({
                            "search": search,
                            "flight": found_flight,
                        })

                # Update last checked
                search.last_checked = datetime.utcnow()
                db.commit()

            return new_flights_by_user
        except Exception as e:
            logger.error(f"Error monitoring searches: {e}")
            return {}
        finally:
            db.close()

    async def _search_flights(
        self,
        departure_code: str,
        arrival_code: str,
        outbound_date: str,
        return_date: Optional[str],
        airlines: List[str],
    ) -> List[Dict]:
        """Search flights from multiple airlines."""
        all_flights = []

        tasks = []
        if "ryanair" in airlines:
            tasks.append(self.ryanair_api.search_flights(
                departure_code, arrival_code, outbound_date, return_date
            ))

        if "wizz_air" in airlines:
            tasks.append(self.wizz_air_api.search_flights(
                departure_code, arrival_code, outbound_date, return_date
            ))

        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, Exception):
                logger.error(f"Error in flight search: {result}")
            elif isinstance(result, list):
                all_flights.extend(result)

        return all_flights

    def get_user_searches(self, user_id: int) -> List[FlightSearch]:
        """Get all searches for a user."""
        db = SessionLocal()
        try:
            return db.query(FlightSearch).filter(FlightSearch.user_id == user_id).all()
        finally:
            db.close()

    def get_user_found_flights(self, user_id: int, notified: bool = False) -> List[FoundFlight]:
        """Get found flights for a user."""
        db = SessionLocal()
        try:
            return db.query(FoundFlight).filter(
                FoundFlight.user_id == user_id,
                FoundFlight.notified == notified,
            ).all()
        finally:
            db.close()

    def mark_flights_notified(self, flight_ids: List[int]):
        """Mark flights as notified."""
        db = SessionLocal()
        try:
            for flight_id in flight_ids:
                flight = db.query(FoundFlight).filter(FoundFlight.id == flight_id).first()
                if flight:
                    flight.notified = True
                    flight.notified_at = datetime.utcnow()
            db.commit()
        finally:
            db.close()
