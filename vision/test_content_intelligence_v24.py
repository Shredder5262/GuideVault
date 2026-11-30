import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "src/Guidevault.Web/wwwroot/app.js"


class OneClickConfirmationV24Tests(unittest.TestCase):
    def test_game_match_confirm_submits_without_native_prompt(self):
        app = APP.read_text(encoding="utf-8")
        body = app.split("const submit=async(action,target)=>{", 1)[1].split("confirm.onclick=", 1)[0]
        self.assertIn("if(action===\'correct\'&&!window.confirm(message))return;", body)
        self.assertNotIn("if(!window.confirm(message))return;", body)
        self.assertIn("confirm.onclick=()=>void submit('confirm')", app)
        self.assertIn("body:JSON.stringify({action,gameId:r.game_id", body)

    def test_unresolved_confirm_submits_without_native_prompt(self):
        app = APP.read_text(encoding="utf-8")
        marker = "save.onclick=async()=>{const c=candidates.find(c=>c.id===select.value)"
        body = app.split(marker, 1)[1].split("\n  }", 1)[0]
        self.assertNotIn("window.confirm", body)
        self.assertIn("body:JSON.stringify({action:'confirm',gameId:c.id", body)

    def test_correct_match_confirmation_is_preserved(self):
        app = APP.read_text(encoding="utf-8")
        self.assertIn("if(action==='correct'&&!window.confirm(message))return;", app)

    def test_workspace_version_is_updated(self):
        app = APP.read_text(encoding="utf-8")
        self.assertIn("data-ci-engine", app)
        self.assertIn("report?.engine_revision", app)


if __name__ == "__main__":
    unittest.main()
