"""The industries and countries the world search goes through, and which to take next.

Data and small helpers only: nothing here reads the database or the network.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

#: Marks a brief filled by the world search, so that reading it knows its country.
WORLD_NOTE = "Filled by the world search."
#: No country and no industry is searched more often than this in one day.
PER_DAY_EACH = 2
#: The part of a day given to what has worked best; the rest goes where least was searched.
BEST_SHARE = 0.7
#: An average counts as this many searches at the overall average before its own.
_SMOOTHING = 3


@dataclass(frozen=True)
class Industry:
    key: str
    name: str
    group: str
    phrase: str


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    #: Other names and the demonym.
    also: tuple[str, ...]
    calling: str
    #: Web endings that show a website belongs here.
    endings: tuple[str, ...]
    cities: tuple[str, ...]

    @property
    def places(self) -> list[str]:
        return [self.name, *self.also, *self.cities]


@dataclass(frozen=True)
class Cell:
    """One search: an industry in a country, or in one of its cities."""

    industry: str
    country: str
    city: str = ""


_GROUPS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "Textiles and fashion": (
        ("textiles", "Textiles and fabrics", "textile fabric manufacturer"),
        ("garments", "Garments", "garment clothing manufacturer"),
        ("leather", "Leather goods", "leather goods manufacturer"),
        ("footwear", "Footwear", "footwear shoe manufacturer"),
        ("jewellery", "Jewellery", "jewellery maker workshop"),
    ),
    "Home and craft": (
        ("furniture", "Furniture", "furniture manufacturer"),
        ("ceramics", "Ceramics and glass", "ceramics pottery manufacturer"),
        ("handicrafts", "Handicrafts and gifts", "handicraft home decor maker"),
        ("cosmetics", "Soap and cosmetics", "soap and cosmetics maker"),
        ("building_materials", "Building materials", "building materials manufacturer"),
    ),
    "Food and farm": (
        ("food_processing", "Food processing", "food processing company"),
        ("bakeries", "Bakeries", "wholesale bakery"),
        ("drinks", "Drinks", "beverage producer"),
        ("farms", "Farms and growers", "family farm grower supplier"),
        ("agro_processing", "Farm produce processing", "agro processing mill"),
    ),
    "Materials and parts": (
        ("metal_parts", "Metal parts", "metal fabrication workshop"),
        ("plastics", "Plastics", "plastic products manufacturer"),
        ("packaging", "Packaging", "packaging manufacturer"),
        ("printing", "Printing", "printing press company"),
        ("chemicals", "Chemicals and paints", "chemical and paint manufacturer"),
    ),
    "Machines and electronics": (
        ("machinery", "Machinery", "industrial machinery manufacturer"),
        ("auto_parts", "Auto parts", "auto parts manufacturer"),
        ("electronics", "Electronics", "electronics manufacturer"),
        ("electrical", "Electrical equipment", "electrical equipment manufacturer"),
    ),
    "Trade and shops": (
        ("wholesalers", "Wholesalers", "wholesale distributor"),
        ("online_shops", "Online shops", "independent online shop"),
        ("exporters", "Importers and exporters", "import export trading company"),
        ("hardware_supplies", "Hardware and trade supplies", "hardware and trade supplies merchant"),
        ("medical_supplies", "Medical supplies", "medical equipment supplier"),
    ),
    "Services": (
        ("hotels", "Hotels", "independent family hotel"),
        ("clinics", "Clinics", "private medical clinic"),
        ("dentists", "Dentists and dental labs", "dental clinic laboratory"),
        ("logistics", "Logistics", "logistics and transport company"),
        ("repair_workshops", "Repair workshops", "equipment repair workshop"),
        ("car_service", "Car service", "car service garage"),
        ("catering", "Catering and events", "catering company"),
        ("laundries", "Laundry and cleaning", "commercial laundry and cleaning company"),
    ),
    "Bookings and customers": (
        ("restaurants", "Restaurants", "independent family restaurant"),
        ("salons", "Salons and spas", "beauty salon and spa"),
        ("gyms", "Gyms and studios", "independent gym fitness studio"),
        ("pharmacies", "Pharmacies", "independent pharmacy"),
        ("opticians", "Opticians", "independent optician"),
        ("vets", "Vets", "veterinary clinic"),
        ("training", "Training centres", "private training centre courses"),
        ("travel", "Travel and tours", "travel agency tour operator"),
        ("rentals", "Equipment rental", "equipment rental company"),
        ("property", "Property managers", "property management company"),
    ),
    "Building": (
        ("construction", "Construction firms", "construction company"),
        ("interiors", "Interior fit-out", "interior fit out contractor"),
        ("installers", "Heating, cooling and electrical", "heating cooling electrical contractor"),
        ("solar", "Solar installers", "solar panel installer"),
    ),
}
INDUSTRIES: tuple[Industry, ...] = tuple(
    Industry(key, name, group, phrase)
    for group, rows in _GROUPS.items() for key, name, phrase in rows
)


def _c(code: str, name: str, also: str, calling: str, endings: str, cities: str) -> Country:
    split = lambda text: tuple(p.strip() for p in text.split(",") if p.strip())  # noqa: E731
    return Country(code, name, split(also), calling, split(endings), split(cities))


#: Mixed by continent, because ties are broken by this order.
COUNTRIES: tuple[Country, ...] = (
    _c("IN", "India", "Indian, Bharat", "91", ".in", "Delhi, Mumbai, Ahmedabad, Bengaluru, Chennai, Ludhiana"),
    _c("US", "United States", "USA, American", "1", ".us", "New York, Los Angeles, Chicago, Houston, Atlanta, Dallas"),
    _c("GB", "United Kingdom", "UK, Britain, British, England, Scotland, Wales", "44", ".uk",
       "London, Birmingham, Manchester, Leeds, Glasgow, Bristol"),
    _c("ZA", "South Africa", "South African", "27", ".za", "Johannesburg, Cape Town, Durban, Pretoria"),
    _c("AU", "Australia", "Australian", "61", ".au", "Sydney, Melbourne, Brisbane, Perth, Adelaide"),
    _c("BR", "Brazil", "Brasil, Brazilian", "55", ".br", "São Paulo, Rio de Janeiro, Belo Horizonte, Curitiba, Porto Alegre"),
    _c("DE", "Germany", "Deutschland, German", "49", ".de", "Berlin, Hamburg, Munich, Cologne, Stuttgart, Frankfurt"),
    _c("AE", "United Arab Emirates", "UAE, Emirates, Emirati", "971", ".ae", "Dubai, Abu Dhabi, Sharjah, Ajman"),
    _c("CA", "Canada", "Canadian", "1", ".ca", "Toronto, Montreal, Vancouver, Calgary, Winnipeg"),
    _c("NG", "Nigeria", "Nigerian", "234", ".ng", "Lagos, Abuja, Kano, Ibadan, Port Harcourt"),
    _c("ID", "Indonesia", "Indonesian", "62", ".id", "Jakarta, Surabaya, Bandung, Medan, Semarang"),
    _c("FR", "France", "French", "33", ".fr", "Paris, Lyon, Marseille, Toulouse, Lille, Nantes"),
    _c("MX", "Mexico", "México, Mexican", "52", ".mx", "Mexico City, Guadalajara, Monterrey, Puebla, León"),
    _c("KE", "Kenya", "Kenyan", "254", ".ke", "Nairobi, Mombasa, Nakuru, Eldoret"),
    _c("VN", "Vietnam", "Viet Nam, Vietnamese", "84", ".vn", "Ho Chi Minh City, Hanoi, Da Nang, Hai Phong"),
    _c("IT", "Italy", "Italia, Italian", "39", ".it", "Milan, Rome, Turin, Bologna, Florence, Naples"),
    _c("NZ", "New Zealand", "New Zealander", "64", ".nz", "Auckland, Wellington, Christchurch, Hamilton"),
    _c("EG", "Egypt", "Egyptian", "20", ".eg", "Cairo, Alexandria, Giza, Mansoura"),
    _c("TR", "Turkey", "Türkiye, Turkish", "90", ".tr", "Istanbul, Ankara, Izmir, Bursa, Gaziantep"),
    _c("ES", "Spain", "España, Spanish", "34", ".es", "Madrid, Barcelona, Valencia, Seville, Bilbao"),
    _c("AR", "Argentina", "Argentine, Argentinian", "54", ".ar", "Buenos Aires, Córdoba, Rosario, Mendoza"),
    _c("BD", "Bangladesh", "Bangladeshi", "880", ".bd", "Dhaka, Chittagong, Gazipur, Narayanganj"),
    _c("NL", "Netherlands", "Holland, Nederland, Dutch", "31", ".nl", "Amsterdam, Rotterdam, Utrecht, Eindhoven"),
    _c("MA", "Morocco", "Maroc, Moroccan", "212", ".ma", "Casablanca, Rabat, Marrakesh, Tangier, Fez"),
    _c("SA", "Saudi Arabia", "Saudi, KSA", "966", ".sa", "Riyadh, Jeddah, Dammam, Mecca"),
    # No demonym: "polish" is also what is done to metal and shoes.
    _c("PL", "Poland", "Polska", "48", ".pl", "Warsaw, Kraków, Łódź, Wrocław, Poznań"),
    _c("CO", "Colombia", "Colombian", "57", ".com.co, .net.co, .org.co", "Bogotá, Medellín, Cali, Barranquilla"),
    _c("GH", "Ghana", "Ghanaian", "233", ".gh", "Accra, Kumasi, Tema, Takoradi"),
    _c("TH", "Thailand", "Thai", "66", ".th", "Bangkok, Chiang Mai, Chonburi, Samut Prakan"),
    _c("BE", "Belgium", "Belgian", "32", ".be", "Brussels, Antwerp, Ghent, Liège"),
    _c("CL", "Chile", "Chilean", "56", ".cl", "Santiago, Valparaíso, Concepción, Antofagasta"),
    _c("MY", "Malaysia", "Malaysian", "60", ".my", "Kuala Lumpur, Johor Bahru, Penang, Shah Alam, Ipoh"),
    _c("PT", "Portugal", "Portuguese", "351", ".pt", "Lisbon, Porto, Braga, Aveiro"),
    _c("TZ", "Tanzania", "Tanzanian", "255", ".tz", "Dar es Salaam, Arusha, Mwanza, Dodoma"),
    _c("SG", "Singapore", "Singaporean", "65", ".sg", "Jurong, Woodlands, Tampines"),
    _c("AT", "Austria", "Österreich, Austrian", "43", ".at", "Vienna, Graz, Linz, Salzburg"),
    _c("PE", "Peru", "Perú, Peruvian", "51", ".pe", "Lima, Arequipa, Trujillo, Chiclayo"),
    _c("PH", "Philippines", "Filipino, Philippine", "63", ".ph", "Manila, Quezon City, Cebu, Davao"),
    _c("CH", "Switzerland", "Schweiz, Suisse, Swiss", "41", ".ch", "Zurich, Geneva, Basel, Bern, Lausanne"),
    _c("TN", "Tunisia", "Tunisian", "216", ".tn", "Tunis, Sfax, Sousse"),
    _c("PK", "Pakistan", "Pakistani", "92", ".pk", "Karachi, Lahore, Faisalabad, Sialkot, Gujranwala"),
    _c("SE", "Sweden", "Sverige, Swedish", "46", ".se", "Stockholm, Gothenburg, Malmö, Uppsala"),
    _c("EC", "Ecuador", "Ecuadorian", "593", ".ec", "Quito, Guayaquil, Cuenca, Ambato"),
    _c("LK", "Sri Lanka", "Sri Lankan", "94", ".lk", "Colombo, Kandy, Galle, Negombo"),
    _c("DK", "Denmark", "Danmark, Danish", "45", ".dk", "Copenhagen, Aarhus, Odense, Aalborg"),
    _c("ET", "Ethiopia", "Ethiopian", "251", ".et", "Addis Ababa, Adama, Hawassa"),
    _c("JP", "Japan", "Japanese", "81", ".jp", "Tokyo, Osaka, Nagoya, Yokohama, Fukuoka"),
    _c("IE", "Ireland", "Irish", "353", ".ie", "Dublin, Cork, Galway, Limerick"),
    _c("DO", "Dominican Republic", "República Dominicana", "1", ".do", "Santo Domingo, La Romana, Punta Cana"),
    _c("NP", "Nepal", "Nepali, Nepalese", "977", ".np", "Kathmandu, Pokhara, Lalitpur, Biratnagar"),
    _c("NO", "Norway", "Norge, Norwegian", "47", ".no", "Oslo, Bergen, Trondheim, Stavanger"),
    _c("SN", "Senegal", "Sénégal, Senegalese", "221", ".sn", "Dakar, Thiès, Saint-Louis"),
    _c("KR", "South Korea", "Korea, Korean", "82", ".kr", "Seoul, Busan, Incheon, Daegu, Daejeon"),
    _c("FI", "Finland", "Suomi, Finnish", "358", ".fi", "Helsinki, Tampere, Turku, Oulu"),
    _c("TW", "Taiwan", "Taiwanese", "886", ".tw", "Taipei, Taichung, Kaohsiung, Tainan"),
    _c("CZ", "Czechia", "Czech Republic, Czech", "420", ".cz", "Prague, Brno, Ostrava, Plzeň"),
    _c("IL", "Israel", "Israeli", "972", ".il", "Tel Aviv, Jerusalem, Haifa"),
    _c("RO", "Romania", "România, Romanian", "40", ".ro", "Bucharest, Cluj-Napoca, Timișoara, Iași, Brașov"),
    _c("QA", "Qatar", "Qatari", "974", ".qa", "Doha, Al Rayyan, Al Wakrah"),
    _c("GR", "Greece", "Hellas, Greek", "30", ".gr", "Athens, Thessaloniki, Patras, Heraklion"),
    _c("OM", "Oman", "Omani", "968", ".om", "Muscat, Salalah, Sohar"),
    _c("HU", "Hungary", "Magyarország, Hungarian", "36", ".hu", "Budapest, Debrecen, Szeged, Győr"),
)

INDUSTRY = {i.key: i for i in INDUSTRIES}
COUNTRY = {c.code: c for c in COUNTRIES}


def ending_matches(country: Country, domain: str | None) -> bool:
    return bool(domain) and domain.lower().endswith(country.endings)


def calls_there(country: Country, phones: Iterable[str | None]) -> bool:
    for phone in phones:
        number = re.sub(r"[^\d+]", "", phone or "")
        if number.startswith("00"):
            number = "+" + number[2:]
        if number.startswith(f"+{country.calling}"):
            return True
    return False


def query_for(cell: Cell) -> str:
    country = COUNTRY[cell.country].name
    place = f"{cell.city}, {country}" if cell.city else country
    return f"{INDUSTRY[cell.industry].phrase} in {place} contact us"


def next_cells(
    history: Iterable[tuple[str, str, str, int]], count: int, *,
    industries_off: Iterable[str] = (), countries_off: Iterable[str] = (),
) -> list[Cell]:
    """The next searches to do, best first.

    ``history`` holds one ``(industry, country, city, reachable companies)`` for
    each search done. A whole country is searched before its cities, in order.
    """
    history = list(history)
    searched = {(i, c, city) for i, c, city, _ in history}
    in_industry, in_country = Counter(h[0] for h in history), Counter(h[1] for h in history)
    got_industry, got_country = Counter(), Counter()
    for industry, country, _, got in history:
        got_industry[industry] += got
        got_country[country] += got
    # Without a single company yet every average is equal, and the day spreads out.
    overall = (sum(got_industry.values()) / len(history)) if history else 0.0

    def average(got: Counter, done: Counter, key: str) -> float:
        return (got[key] + overall * _SMOOTHING) / (done[key] + _SMOOTHING)

    left = []  # (pass, industry position, country position, cell, score)
    off_i, off_c = set(industries_off), set(countries_off)
    for i, industry in enumerate(INDUSTRIES):
        if industry.key in off_i:
            continue
        for c, country in enumerate(COUNTRIES):
            if country.code in off_c:
                continue
            score = (average(got_industry, in_industry, industry.key)
                     * average(got_country, in_country, country.code))
            for level, city in enumerate(("", *country.cities)):
                if (industry.key, country.code, city) not in searched:
                    cell = Cell(industry.key, country.code, city)
                    left.append((level, i, c, cell, round(score, 9)))

    today_i, today_c = Counter(), Counter()
    picked: list[Cell] = []
    best = round(count * BEST_SHARE)

    def order(entry: tuple) -> tuple:
        _, i, c, cell, score = entry
        today = today_i[cell.industry] + today_c[cell.country]
        seen = in_industry[cell.industry] + in_country[cell.country]
        if len(picked) < best:
            return (-score, today, seen, i, c)
        return (seen + today, today, i, c)

    while left and len(picked) < count:
        free = [
            e for e in left
            if today_i[e[3].industry] < PER_DAY_EACH and today_c[e[3].country] < PER_DAY_EACH
        ] or left
        level = min(e[0] for e in free)
        entry = min((e for e in free if e[0] == level), key=order)
        left.remove(entry)
        cell = entry[3]
        today_i[cell.industry] += 1
        today_c[cell.country] += 1
        picked.append(cell)
    return picked
