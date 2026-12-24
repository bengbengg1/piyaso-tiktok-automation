from unittest import TestCase
from unittest.mock import Mock,patch
import preview_one as p
from vendor import tiktokautouploader as up

class Preview(TestCase):
    def test_queue(self):
        ident=p.library.identifier('Örnek cümle')
        obj=dict(id=ident,headline='Örnek cümle',caption='Test')
        def entries(client,prefix):
            return [(prefix+x+'.json',None) for x in (['reserved'] if prefix==p.library.CLAIMS else ['reserved','used',ident])]
        def read(client,key):
            return {'used':True} if 'used/used' in key else obj if key.startswith(p.library.STOCK) else None
        with patch.object(p.library,'keys',entries),patch.object(p.library,'get',read):
            self.assertEqual(p.queue_item(None),obj)
        with patch.object(p.library,'keys',return_value=[]),self.assertRaises(p.library.StockEmpty):
            p.queue_item(None)

    def test_studio(self):
        page=Mock()
        page.url='https://www.tiktok.com/@piyasoo.com'
        page.locator.return_value.inner_text.return_value='örnek'
        page.locator.return_value.first.locator.return_value.inner_text.return_value='Ses'
        page.locator.return_value.count.return_value=1
        page.locator.return_value.nth.return_value.locator.return_value.count.return_value=1
        page.locator.return_value.nth.return_value.locator.return_value.inner_text.return_value='Ses'
        with patch.object(up.time,'sleep'):
            self.assertEqual(p.studio(page,'test.mp4','örnek'),'Ses')
        page.get_by_role.assert_called_once_with('button',name='Save',exact=True)
        self.assertNotIn('Post',str(page.mock_calls))

    def test_stop(self):
        page=Mock(url='https://www.tiktok.com/login')
        page.wait_for_url.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            p.studio(page,'test.mp4','örnek')
        page.set_input_files.assert_not_called()
