import unittest
from brand import correct


class Spelling(unittest.TestCase):
    def test_app_vs_activity(self):
        for old,new in [('Piyaso’da piyaso yapıyoruz','Piyasoo’da piyasa yapıyoruz'),
                        ('Piyasoo’ya bak','Piyasoo’ya bak'),
                        ('piyasoya çıkınca','Piyasaya çıkınca'),
                        ('Lara piyasosu','Lara piyasası'),
                        ('PİYASONUN NABZI','PİYASANIN NABZI'),
                        ('Piyaso uygulaması','Piyasoo uygulaması')]:
            self.assertEqual(correct(old),new)
            self.assertEqual(correct(new),new)
