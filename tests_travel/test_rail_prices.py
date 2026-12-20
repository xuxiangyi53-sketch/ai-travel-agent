import unittest

from rail_12306 import (
    _iso_travel_date,
    _parse_rows,
    apply_ticket_prices,
)


class RailPriceParsingTest(unittest.TestCase):
    def test_parse_rows_keeps_price_query_fields(self):
        fields = [""] * 36
        fields[2] = "80000G28860I"
        fields[3] = "G2886"
        fields[6] = "KOM"
        fields[7] = "CXW"
        fields[8] = "07:34"
        fields[9] = "12:23"
        fields[10] = "04:49"
        fields[11] = "Y"
        fields[13] = "20261221"
        fields[16] = "01"
        fields[17] = "06"
        fields[30] = "有"
        fields[35] = "POMO"
        raw = "|".join(fields)

        trains = _parse_rows({"result": [raw]}, {"KOM": "昆明南", "CXW": "重庆西"}, "2026-12-21")

        self.assertEqual(len(trains), 1)
        train = trains[0]
        self.assertEqual(train["travelDate"], "2026-12-21")
        self.assertEqual(train["fromStationNo"], "01")
        self.assertEqual(train["toStationNo"], "06")
        self.assertEqual(train["seatTypes"], "POMO")
        self.assertEqual(train["seats"], [{"type": "二等座", "count": "有票"}])

    def test_apply_ticket_prices_maps_known_seat_codes_and_lowest_price(self):
        train = {
            "seats": [
                {"type": "商务座", "count": "8 张"},
                {"type": "一等座", "count": "有票"},
                {"type": "二等座", "count": "有票"},
                {"type": "无座", "count": "有票"},
            ]
        }
        price_data = {
            "A9": "¥1040.0",
            "9": "10400",
            "M": "¥568.0",
            "O": "¥356.0",
            "WZ": "¥356.0",
            "OT": [],
            "train_no": "80000G289402",
        }

        apply_ticket_prices(train, price_data)

        self.assertEqual([s.get("price") for s in train["seats"]], [1040.0, 568.0, 356.0, 356.0])
        self.assertEqual(train["price"], 356.0)

    def test_iso_travel_date_accepts_compact_12306_date(self):
        self.assertEqual(_iso_travel_date("20261221"), "2026-12-21")
        self.assertEqual(_iso_travel_date("2026-12-21"), "2026-12-21")


if __name__ == "__main__":
    unittest.main()
