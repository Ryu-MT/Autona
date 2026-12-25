"""The /api/v1 routes, one module per subject (src/AutonaApiV1.py puts them
together; its docstring says what the API is).

- Base: the blueprint and what every route is built on. Images: an image in a
  request body. Neither has a route.
- The others register their routes on Base's blueprint as they are imported,
  and import nothing from each other: what two of them need goes to Base.

Importing any of them builds nothing (pitfalls #1): the singletons
(`.instance`) are created by src/bootstrap.py and read per request.
"""
