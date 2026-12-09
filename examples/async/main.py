'''An async entry point: main() can await things before and while the app
runs. On the desktop asyncio.run() drives it; in the browser the page finds
"async def main" and schedules it on the event loop that is already running
(the block at the bottom is skipped there).'''
import asyncio

from kivy.app import App
from kivy.uix.label import Label


class AsyncApp(App):
    greeting = ''

    def build(self):
        self.label = Label(font_size='30sp')
        return self.label

    def on_start(self):
        self.counter = asyncio.ensure_future(self.count())

    def on_stop(self):
        self.counter.cancel()

    async def count(self):
        seconds = 0
        while True:
            self.label.text = f'{self.greeting}\n{seconds} s'
            seconds += 1
            await asyncio.sleep(1)


async def main():
    # anything awaitable before the app starts: a download, a database, ...
    await asyncio.sleep(0.5)
    app = AsyncApp()
    app.greeting = 'started after an await'
    await app.async_run()


if __name__ == '__main__':
    asyncio.run(main())
