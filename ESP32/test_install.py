import unittest
from unittest.mock import patch, Mock
import install

class Installer(unittest.TestCase):
    def test_settings(self):
        result=install.setup_line("Hi Fi","spaces ok","10.1.2.3","marantz","a"*48)
        self.assertTrue(result.startswith(b"HIFJORD-SET 4869204669 737061636573206f6b 10.1.2.3 marantz "))
        self.assertNotIn(b"spaces ok",result)
        for ip in ["0.0.0.0","8.8.8.8","localhost","192.168.1.2:80"]:
            with self.assertRaises(ValueError):
                install.setup_line("A","12345678",ip,"onkyo","a"*48)

    @patch("install.check_image")
    @patch("install.subprocess.run")
    def test_write(self,run,check):
        for code,report in [(1,"Detected flash size: 4MB"),(0,"Detected flash size: 2MB"),(0,"Unknown")]:
            run.reset_mock()
            run.return_value=Mock(returncode=code,stdout=report)
            with self.assertRaises(ValueError):
                install.flash("sample")
            self.assertEqual(run.call_count,1)
        run.return_value=Mock(returncode=0,stdout="Detected flash size: 4MB")
        run.reset_mock()
        with patch("builtins.input",return_value="no"),self.assertRaises(SystemExit):
            install.flash("sample")
        self.assertEqual(run.call_count,1)
        run.reset_mock()
        with patch("builtins.input",return_value="FLASH"):
            install.flash("sample")
        self.assertEqual([c.args[0][-3] for c in run.call_args_list[1:]],["write-flash","verify-flash"])

if __name__=="__main__":
    unittest.main()
