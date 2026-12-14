- Replace every `throw new \LogicException()` stub in your files; keep the contract's public signatures; add private
  methods freely.
- The check reads syntax only: run your class's tests or a small `php -r` that calls the code you wrote to find a wrong
  name before the test round does.
