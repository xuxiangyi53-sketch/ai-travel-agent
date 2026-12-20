import unittest

from flight_ly import FlightSearchError, _parse_flight_blocks, search_flights


class FlightLyParserTest(unittest.TestCase):
    def test_parse_ssr_flight_items(self):
        html = """
        <div class="flight-item">
          <p class="flight-item-name">四川航空3U8283</p>
          <div class="head-times-info">
            <strong>06:55</strong><em>长水机场</em>
            <div class="f-line-to"><i>1h35m</i></div>
            <strong>08:30</strong><em>江北机场T3</em>
          </div>
          <span class="flight-item-type">空客A320(中)</span>
          <div class="head-prices"><em>¥400</em></div>
        </div>
        <div class="flight-item">
          <p class="flight-item-name">东方航空MU5863</p>
          <strong>07:55</strong><em>长水机场</em><i>1h25m</i>
          <strong>09:20</strong><em>江北机场T3</em><em>¥440</em>
        </div>
        """
        flights = _parse_flight_blocks(html)
        self.assertEqual(2, len(flights))
        self.assertEqual("3U8283", flights[0]["flightNo"])
        self.assertEqual("四川航空", flights[0]["airline"])
        self.assertEqual("06:55", flights[0]["departTime"])
        self.assertEqual("江北机场T3", flights[0]["toStation"])
        self.assertEqual("1小时35分", flights[0]["duration"])
        self.assertEqual(400.0, flights[0]["price"])

    def test_reject_past_date_without_network(self):
        with self.assertRaises(FlightSearchError) as ctx:
            search_flights("昆明", "重庆", "2000-01-01")
        self.assertEqual("DATE_PAST", ctx.exception.code)

    def test_reject_invalid_date(self):
        with self.assertRaises(FlightSearchError) as ctx:
            search_flights("昆明", "重庆", "12-19")
        self.assertEqual("DATE_INVALID", ctx.exception.code)


if __name__ == "__main__":
    unittest.main()
