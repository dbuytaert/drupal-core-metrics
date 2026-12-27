"""The dashboard renders in a real browser, in every range it offers, and every section gets
its cards. Charts have no per-chart error isolation, so one runtime error anywhere
blanks every chart; a leftover variable reference once did exactly that while every other
test passed. Chrome ships on GitHub's Ubuntu runners, so this needs nothing installed.
"""
import functools
import http.server
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).parent.parent
CHROME = next((path for path in (os.environ.get("CHROME"), shutil.which("google-chrome"), shutil.which("chromium"),
                                 "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
               if path and Path(path).exists()), None)
SECTIONS = ["activity", "people", "security", "codebase", "api", "quality", "performance"]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *arguments):
        pass


# Selects every start and end the page offers, leaves it on the range it opened with, and
# there asks every chart with labels for the tooltip of each of them.
SELECT_EVERY_RANGE = """<script>
    addEventListener('error', event => { document.body.dataset.errors += event.message; });
    const waiting = setInterval(() => {
        const [start, end] = ['range-start', 'range-end'].map(id => document.getElementById(id));
        if (!end.options.length) return;
        clearInterval(waiting);
        Chart.defaults.animation = false;
        document.body.dataset.errors = '';
        const opening = [start.value, end.value];
        const ranges = [...start.options].flatMap(first => [...end.options].map(last => [first.value, last.value]));
        for (const range of [...ranges, opening]) {
            [start.value, end.value] = range;
            start.dispatchEvent(new Event('change'));
            // A section header with no card after it. A range that ends early can hold too little.
            const empty = document.querySelector('.section-header:has(+ .section-header), .section-header:last-child');
            if (empty && !end.value) document.body.dataset.errors += `Nothing in ${empty.id} from ${start.value}. `;
        }
        for (const chart of Object.values(Chart.instances)) {
            chart.data.labels.forEach((label, index) => {
                const points = chart.data.datasets.map((dataset, datasetIndex) => ({ datasetIndex, index }))
                    .filter(({ datasetIndex }) => chart.data.datasets[datasetIndex].data[index] != null);
                chart.tooltip.setActiveElements(points, { x: 0, y: 0 });
                chart.tooltip.update(true);
            });
        }
        document.body.dataset.rangesSelected = ranges.length;
    }, 50);
</script></body>"""


def rendered(page: str) -> str:
    """The DOM of the page with this source once every range has been selected, without its
    scripts, whose source text would otherwise pass for rendered markup."""
    with tempfile.TemporaryDirectory() as directory:
        for name in ("chart-rules.js", "data.json"):
            shutil.copy(REPOSITORY / name, directory)
        Path(directory, "index.html").write_text(page.replace("</body>", SELECT_EVERY_RANGE))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=directory))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            dom = subprocess.run(
                [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox", "--virtual-time-budget=20000",
                 "--dump-dom", f"http://127.0.0.1:{server.server_address[1]}/index.html"],
                capture_output=True, text=True, timeout=120, check=True).stdout
        finally:
            server.shutdown()
            server.server_close()
    return re.sub(r"<script\b[^>]*>.*?</script>", "", dom, flags=re.DOTALL)


class ChartsShareTheirLookTest(unittest.TestCase):
    """A chart says what it holds, and the function drawing its kind decides how it looks.
    When each chart set its own style, two stacked charts listed their legend upside down, one
    bar chart out of six drew an unfinished year, and nobody noticed."""

    def test_only_the_shared_functions_and_the_two_one_offs_build_a_chart(self):
        html = (REPOSITORY / "index.html").read_text()
        functions = re.split(r"\n        function (?=\w)", html)
        builders = {function.split("(", 1)[0] for function in functions[1:] if "new Chart(" in function}
        self.assertEqual(builders, {
            "createBarChart", "createTrendChart", "createPinnedMetricChart",
            # Forms no other chart has: a year against a band of years, and two panels with
            # direct labels in place of a legend.
            "createActivityVsNormalChart", "createTypeCoverageChart"})


# Skipped on a machine without a browser, never in CI, where a silent skip would pass
# without testing anything.
@unittest.skipUnless(CHROME or os.environ.get("CI"), "needs Chrome or Chromium")
class DashboardRendersTest(unittest.TestCase):

    def setUp(self):
        self.assertTrue(CHROME, "CI needs Chrome or Chromium to render the dashboard")

    def test_every_range_and_tooltip_renders_and_every_section_has_its_cards(self):
        # A range ending while complexity sat above its threshold, 2002 to 2013, once crashed
        # the page while the range it opens with rendered, and so did the tooltip of a stacked
        # chart where all it holds is zero, as deprecations were in 2011.
        dom = rendered((REPOSITORY / "index.html").read_text())
        self.assertRegex(dom, 'data-ranges-selected="[1-9]')
        self.assertIn('data-errors=""', dom)
        sections = dom.split('<div class="section-header" id="')[1:]
        self.assertEqual([section.split('"', 1)[0] for section in sections], SECTIONS)
        for section in sections:
            self.assertIn('class="card"', section, section.split('"', 1)[0])

    def test_a_runtime_error_in_one_chart_is_caught(self):
        # The check above has to be able to fail.
        chart = "function createLcom4Chart(container, snapshots) {"
        source = (REPOSITORY / "index.html").read_text()
        self.assertEqual(source.count(chart), 1)
        dom = rendered(source.replace(chart, chart + " undefinedReference;"))
        self.assertIn("undefinedReference is not defined", dom)


if __name__ == "__main__":
    unittest.main()
