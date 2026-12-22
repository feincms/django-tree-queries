Change log
==========

Next version
~~~~~~~~~~~~

0.33 (2026-12-22)
~~~~~~~~~~~~~~~~~

- Fixed reusing tree querysets after they have been evaluated, e.g. in a
  ``pk__in`` subquery (a regression in 0.26), with ``|``, ``update()`` or
  ``without_tree_fields()``. Generating the SQL modified the queryset's query.
- Documented that negative sibling ordering values aren't sorted correctly on
  SQLite, MySQL and MariaDB when ordering by a single integer field.
- Fixed tree queries for models whose table or column names need quoting
  (reserved words, mixed case) and for ``db_column`` on the primary key or on
  ``parent``.
- **Backwards incompatible:** ``with_tree_fields()``, ``without_tree_fields()``,
  ``order_siblings_by()``, ``tree_filter()``, ``tree_exclude()``,
  ``tree_fields()``, ``ancestors()`` and ``descendants()`` return a new queryset
  as Django's queryset methods do, instead of modifying the queryset they are
  called on. Use the return value. Before, calling e.g. ``tree_filter()`` on an
  evaluated queryset silently returned the unfiltered results.
- Fixed ``tree_fields()`` with the ``parent`` field, with the same field used
  several times and with names which need quoting or are also model field
  names. ``tree_fields()`` raises a helpful error for the
  names used by the tree itself and for ``"pk"``.
- Fixed ``ordering = ["pk"]`` and ``order_siblings_by("pk")``.
- Fixed ``{% recursetree %}`` crashing when only some siblings have a ``NULL``
  ordering value.
- Fixed ``ancestors()`` when called with a primary key and without
  ``include_self=True``, and on querysets which don't contain the node itself.
- Fixed ``CharField`` primary keys on PostgreSQL. The values of text fields in
  ``tree_path`` and ``tree_fields()`` aren't converted to integers anymore if they
  look like numbers, e.g. ``"007"`` stays as it is.
- Fixed ``explain()`` on SQLite and with options, e.g. ``analyze=True``.
- Fixed ``tree_filter()`` with filters which cannot match anything, e.g.
  ``tree_filter(pk__in=[])``.
- Moving nodes in ``TreeAdmin`` happens in a transaction, and moves which violate
  a database constraint, e.g. a ``unique_together`` which includes ``parent``,
  show an error message instead of crashing.
- Fixed moving nodes in front of siblings with position 0 in ``TreeAdmin``. Both
  nodes had the same position afterwards when moving to the first child, and
  ``OrderableTreeNode`` moved the node to the end when moving before.
- Moving nodes in ``TreeAdmin`` adds an entry to the node's history.

0.32 (2026-12-22)
~~~~~~~~~~~~~~~~~

- **Security:** The move view of ``TreeAdmin`` also requires the new parent to
  be in the admin's ``get_queryset()``. Moving a node before or after another
  node puts it below that node's parent, which could be a node hidden from the
  user. Only matters for admins which restrict ``get_queryset()``; a low
  severity hardening.
- **Security:** ``AncestorFilter`` takes its choices and the selected node from
  the admin's ``get_queryset()`` instead of the model's default manager, so it
  doesn't list nodes hidden from the user anymore. A low severity hardening,
  too. It also works with primary keys not named ``id`` now.
- Documented that moves to the root level can't be checked against a parent:
  admins which restrict users to a subtree have to reject them in
  ``is_valid_move``.
- Documented that siblings need distinct values when ordering by a single
  integer field: since the rank table is avoided in this case (0.20), the
  descendants of siblings with the same value are mixed up. Use
  ``ordering = ["position", "id"]`` if values may repeat.

0.31 (2026-12-17)
~~~~~~~~~~~~~~~~~

- Fixed the move view of ``TreeAdmin``: it now requires change permission on
  the moved node and on its new parent. Before, every staff user who could
  open the admin could move any node returned by ``get_queryset()``, even
  without any permission on the model.

0.30.1 (2026-11-26)
~~~~~~~~~~~~~~~~~~~

- Clipped the collapse toggle in ``TreeAdmin``'s changelist to its cell. It
  overflowed the last row by a few pixels, which made the results scroll
  vertically and sometimes swallowed the page's scrolling.

0.30 (2026-11-26)
~~~~~~~~~~~~~~~~~

- Added Python 3.15 to the CI. Stopped testing Django 4.2 on Python 3.14,
  which Django 4.2 doesn't support. Each Django version is now only tested
  with the oldest and newest Python version it supports.
- The admin CSS uses Django's admin variables for the text colour and the
  border radius of the move buttons (``--button-fg``, ``--admin-radius``), so
  that themes built on the variables apply to them too.
- The tree lines in ``TreeAdmin``'s changelist are drawn with CSS instead of
  box-drawing characters, so that they span the whole row whatever its
  height and no longer leave gaps with themes using more padding.

0.29 (2026-11-19)
~~~~~~~~~~~~~~~~~

- Added tree rules: checks of a node's place in the tree, declared as a
  ``tree_rules`` list on models and their mixins and collected along the MRO
  (``tree_queries.admin.collect_tree_rules``). A rule is a callable
  ``rule(node, ancestors)`` returning a message or ``None``.
  ``TreeAdmin``'s changelist marks the rows breaking one with a warning sign,
  expands the tree down to them and names them in a warning above the list,
  without additional queries. ``TreeAdmin.tree_rules`` adds admin-only rules,
  ``TreeAdmin.get_tree_rules()`` decides per request.
- The changelist expands the path down to every row containing an element
  with a ``data-tree-reveal`` attribute, whatever ``initiallyCollapseDepth``
  says. Only the ancestors are expanded, not their other subtrees.


0.28 (2026-10-23)
~~~~~~~~~~~~~~~~~

- Added ``TreeAdmin.is_valid_move()`` which can be overridden to restrict
  where nodes may be moved in the admin. Rejected moves now show their
  validation errors as individual messages and reload the changelist instead
  of only showing a generic alert.

0.27 (2026-10-20)
~~~~~~~~~~~~~~~~~

- Dropped support for Django < 4.2 and Python < 3.10.
- Switched ``TreeAdmin`` from the deprecated ``JS(src, {...})`` form of
  django-js-asset to ``Script(src, **attrs)``. The ``admin`` extra now requires
  ``django-js-asset>=4.0``.
- Fixed a crash in ``TreeArrayField.from_db_value()`` when a nullable field is
  used as a custom tree field (``tree_fields()``) or as the sibling ordering
  field and has a ``NULL`` value: MySQL/MariaDB's ``CONCAT()`` propagates
  ``NULL`` through the whole tree column once one is encountered, and
  PostgreSQL's native arrays keep the ``NULL`` as an element. Both cases
  crashed ``from_db_value()`` since it assumed every element could be
  converted to ``int``.


0.26 (2026-09-07)
~~~~~~~~~~~~~~~~~

- Fixed ``TreeAdmin``'s changelist ordering: the tree fields refactoring in
  0.26a1 made explicit ``order_by()`` calls win over the depth-first ordering,
  and the admin changelist always orders explicitly (by the model's
  ``Meta.ordering``, or by ``-pk``). The tree was shown as a flat list, which
  made the indentation, the collapsing and the move controls useless. The
  changelist orders by the ``tree_ordering`` annotation again unless an
  ordering has been requested explicitly, either by setting ``ordering`` on the
  ``ModelAdmin`` or by clicking a column header.
- Stopped using ``QuerySet.extra()``: Django might deprecate its
  ``select``, ``where`` and ``order_by`` arguments (`django/django#16681
  <https://github.com/django/django/pull/16681>`__). The tree fields are
  queryset annotations now and the ``__tree`` CTE is joined using a real
  ``INNER JOIN``.
- Tree fields can be used in ``filter()``, ``exclude()``, ``order_by()`` and
  ``values()`` calls now, which replaces the ``.extra()`` recipes for limiting
  the tree depth and for breadth-first search::

      # Was: .extra(where=["__tree.tree_depth <= %s"], params=[2])
      Node.objects.with_tree_fields().filter(tree_depth__lte=2)

      # Was: .extra(order_by=["__tree.tree_depth", "__tree.tree_ordering"])
      Node.objects.with_tree_fields().order_by("tree_depth", "tree_ordering")

      # Was: .values("name", tree_depth=RawSQL("tree_depth", ()))
      Node.objects.with_tree_fields().values("name", "tree_depth")

  ``.extra()`` keeps working for now, so there's no need to rush.
- **Backwards incompatible**: An explicit ``order_by()`` now replaces the
  depth-first tree ordering instead of being silently ignored.
- ``.values()`` and ``.values_list()`` return converted ``tree_path`` and
  ``tree_ordering`` values on all backends now, not just on PostgreSQL.
- ``descendants()`` passes the primary key as a bound parameter instead of
  interpolating it into the SQL string.
- ``tree_depth`` and ``tree_path`` can be filtered, ``tree_ordering`` cannot:
  the encoding of sibling ordering values isn't part of the public API, so
  filtering it raises a ``FieldError`` instead of silently returning nothing.
- ``tree_path__contains`` accepts nodes as well as primary keys.
- ``union()``, ``intersection()`` and ``difference()`` raise a
  ``NotSupportedError`` explaining the problem and the workaround instead of
  failing with a confusing ``TypeError`` from ``get_compiler()`` (or, once that
  was fixed, with a SQL syntax error).

0.25 (2026-08-28)
~~~~~~~~~~~~~~~~~

- Avoided the ``SQLCompiler.quote_name_unless_alias()`` deprecation warning on
  Django 6.1+ by using the new ``quote_name()`` method instead (#120).
- Added Django 6.1 to the CI matrix.
- Fixed a bug where the rank-table-skipping query optimization referenced
  fields by their Python attribute name instead of their actual database
  column, breaking sibling ordering and ``tree_fields()`` for fields with a
  custom ``db_column``.
- Fixed ``TreeAdmin``'s "move as last child" and "move to root" actions:
  they reset ``position_field`` to ``0`` and relied on the model's ``save()``
  to recompute a correct position, which only ``OrderableTreeNode`` does.
  For plain ``TreeNode`` subclasses with a ``position_field`` this silently
  moved the node to the *first* position instead of the last. The position
  is now computed explicitly, matching the other move actions.

0.24 (2026-03-25)
~~~~~~~~~~~~~~~~~

**Breaking changes:**

- ``tree_fields()`` now raises ``ValueError`` when attempting to use the model's
  primary key field (previously caused ``ProgrammingError`` on PostgreSQL with
  ambiguous column error). If you were catching ``ProgrammingError`` for this
  case, catch ``ValueError`` instead.
- Passing an invalid type as ``sibling_order`` now raises ``TypeError`` instead
  of ``ValueError`` because that's the more appropriate exception type.

**Bug fixes and improvements:**

- Fixed a bug where the ``{% recursetree %}`` template tag would show stale
  data on subsequent renders because the children cache was stored on the node
  instance instead of in ``context.render_context``.
- Fixed a bug where ``{% recursetree %}`` inside a ``{% for %}`` loop would
  render only the first queryset's children for all iterations (#104).
- Fixed compatibility with Django main (6.1+) which now quotes all SQL
  identifiers including table aliases; tree querysets used as subqueries (e.g.
  ``filter(pk__in=node.descendants())``) no longer fail on PostgreSQL.
- Added Python 3.14 and Django 6.0 to the CI matrix; dropped intermediate
  non-LTS versions (Django 4.1, 5.0, 5.1 and Python 3.11) while retaining
  old-but-still-used versions (Python 3.8, Django 3.2).
- Added documentation clarifying when tree fields are available: they are only
  present on queries using ``with_tree_fields()`` and are NOT available after
  ``Model.objects.create()``, ``instance.save()``, or
  ``instance.refresh_from_db()``.
- Added documentation on how to access tree fields in ``.values()`` calls using
  ``RawSQL``, including caveats about database compatibility and stability.
- Added documentation clarifying ``select_related()`` support: it works when
  querying from the tree model but not when querying from related models.
  Included workarounds using ``prefetch_related()`` and manual fetching.
- Added note in the django-mptt migration section about ``add_related_count()``
  not being directly supported, with a link to mptt-labeled GitHub issues for
  community-contributed solutions.
- Added documentation for union, intersection, and difference operations not
  being supported with tree querysets, with a workaround using regular querysets
  then adding tree fields.
- Added documentation for limiting tree depth using ``.extra()`` and limiting
  children per node using model validation, with examples for checking depth
  programmatically.
- Added documentation about limitations with complex aggregations and subqueries
  due to top-down CTE construction, with pointers to django-cte for more complex
  requirements.

0.23 (2025-11-27)
~~~~~~~~~~~~~~~~~

- Added a new ``OrderableTreeNode`` base class which includes a position field
  for ordering among siblings, and started recommending it.


0.22 (2025-11-06)
~~~~~~~~~~~~~~~~~

- Made the new ``tree_queries.admin`` module importable when
  ``django-js-asset`` isn't installed so that ``compilemessages`` and other
  tools automatically importing this module are allowed to work.
- Added an example migration to the documentation for migrating from
  django-mptt to django-tree-queries. Thanks to @felixmm for providing this!
- Avoided fetching ancestors of nodes without parents. Thanks to @felixmm!
- Added a system check which verifies that ``"tree_queries"`` has been added to
  ``INSTALLED_APPS`` if using the ``TreeAdmin`` model admin class.


0.21 (2025-09-16)
~~~~~~~~~~~~~~~~~

- Added the missing ``FieldDoesNotExist`` import. Thanks Kircheneer.
- Fixed all errors reported by pre-commit and started running hooks
  automatically.
- Added ``TreeAdmin`` class for Django admin with intuitive tree
  management, node moving capabilities, and support for both positioned and
  unpositioned trees. Requires ``django-js-asset`` which is included in the new
  ``admin`` extra.


0.20 (2025-06-11)
~~~~~~~~~~~~~~~~~

- Added Python 3.13, Django 5.1 and 5.2 to the testsuite.
- Added tests showing that ``.descendants().update(...)`` doesn't work, but
  ``.filter(pk__in=....descendants()).update(...)`` does.
- Added Python 3.13 to the testsuite.
- Converted the tests to use pytest.
- Added a ``tree_info`` template tag and a ``recursetree`` template block.
- Optimized the performance by avoiding the rank table altogether in the simple
  case of an ascending ordering on a single field. If that's not possible, the
  README now documents using ``.tree_filter()`` and ``.tree_exclude()`` to
  filter the queryset before running the recursive CTE.
- Improved the test coverage.


0.19 (2024-04-25)
~~~~~~~~~~~~~~~~~

- Reimplemented the rank table construction using a real queryset; this enables
  support for pre-filtering the tree queryset using ``.tree_filter()`` and
  ``.tree_exclude()``. Thanks rhomboss!
- Added a ``.tree_fields()`` method to allow adding additional columns to the
  tree queryset, allowing collecting ancestors fields directly when running the
  initial query. For example, ``.tree_fields(tree_names="name")`` will collect
  all ``name`` fields in a ``tree_fields`` array on the model instances. For
  now the code only supports string fields and integer fields.


0.18 (2024-04-03)
~~~~~~~~~~~~~~~~~

- Fixed broken SQL which was generated when using a tree query with
  ``EXISTS()`` subqueries.


0.17 (2024-03-26)
~~~~~~~~~~~~~~~~~

- Preserved the tree ordering even when using ``.values()`` or
  ``.values_list()``. Thanks Glenn Matthews!
- Added support for descending sibling ordering, multi-field sibling ordering,
  and related field sibling ordering. Thanks rhomboss!


0.16 (2023-11-29)
~~~~~~~~~~~~~~~~~

- Added Python 3.12, Django 5.0.
- Fixed a problem where ``.values()`` would return an incorrect mapping. Thanks
  Glenn Matthews!
- Started running tests periodically to catch bugs earlier.


0.15 (2023-06-19)
~~~~~~~~~~~~~~~~~

- Switched to ruff and hatchling.
- Dropped Django 4.0.
- Added Python 3.11.
- Added a ``.without_tree_fields()`` method which calls
  ``.with_tree_fields(False)`` in a way which doesn't trigger the flake8
  boolean trap linter.


`0.14`_ (2023-01-30)
~~~~~~~~~~~~~~~~~~~~

.. _0.14: https://github.com/matthiask/django-tree-queries/compare/0.13...0.14

- Changed the behavior around sibling ordering to warn if using
  ``Meta.ordering`` where ordering contains more than one field.
- Added Django 4.2a1 to the CI.
- Django 5.0 will require Python 3.10 or better, pruned the CI jobs list.
- Added quoting to the field name for the ordering between siblings so that
  fields named ``order`` can be used. Thanks Tao Bojlén!
- Narrowed exception catching when determining whether the ordering field is an
  integer field or not. Thanks Tao Bojlén.


`0.13`_ (2022-12-08)
~~~~~~~~~~~~~~~~~~~~

.. _0.13: https://github.com/matthiask/django-tree-queries/compare/0.12...0.13

- Made it possible to use tree queries with multiple table inheritance. Thanks
  Olivier Dalang for the testcases and the initial implementation!


`0.12`_ (2022-11-30)
~~~~~~~~~~~~~~~~~~~~

.. _0.12: https://github.com/matthiask/django-tree-queries/compare/0.11...0.12

- Removed compatibility with Django < 3.2, Python < 3.8.
- Added Django 4.1 to the CI.
- Fixed ``.with_tree_fields().explain()`` on some databases. Thanks Bryan
  Culver!


`0.11`_ (2022-06-10)
~~~~~~~~~~~~~~~~~~~~

.. _0.11: https://github.com/matthiask/django-tree-queries/compare/0.10...0.11

- Fixed a crash when running ``.with_tree_fields().distinct().count()`` by 1.
  avoiding to select tree fields in distinct subqueries and 2. trusting the
  testsuite.


`0.10`_ (2022-06-07)
~~~~~~~~~~~~~~~~~~~~

.. _0.10: https://github.com/matthiask/django-tree-queries/compare/0.9...0.10

- Fixed ordering by string fields to actually work correctly in the presence of
  values of varying length.


`0.9`_ (2022-04-01)
~~~~~~~~~~~~~~~~~~~

.. _0.9: https://github.com/matthiask/django-tree-queries/compare/0.8...0.9

- Added ``TreeQuerySet.order_siblings_by`` which allows specifying an ordering
  for siblings per-query.


`0.8`_ (2022-03-09)
~~~~~~~~~~~~~~~~~~~

.. _0.8: https://github.com/matthiask/django-tree-queries/compare/0.7...0.8

- Added pre-commit configuration to automatically remove some old-ish code
  patterns.
- Fixed a compatibility problem with the upcoming Django 4.1.


`0.7`_ (2021-10-31)
~~~~~~~~~~~~~~~~~~~

.. _0.7: https://github.com/matthiask/django-tree-queries/compare/0.6...0.7

- Added a test with a tree node having a UUID as its primary key.


`0.6`_ (2021-07-21)
~~~~~~~~~~~~~~~~~~~

- Fixed ``TreeQuerySet.ancestors`` to support primary keys not named ``id``.
- Changed the tree compiler to only post-process its own database results.
- Added ``**kwargs``-passing to ``TreeQuery.get_compiler`` for compatibility
  with Django 4.0.


`0.5`_ (2021-05-12)
~~~~~~~~~~~~~~~~~~~

- Added support for adding tree fields to queries by default. Create a
  manager using ``TreeQuerySet.as_manager(with_tree_fields=True)``.
- Ensured the availability of the ``with_tree_fields`` configuration
  also on subclassed managers, e.g. those used for traversing reverse
  relations.
- Dropped compatibility with Django 1.8 to avoid adding workarounds to
  the testsuite.
- Made it possible to use django-tree-queries in more situations involving
  JOINs. Thanks Safa Alfulaij for the contribution!


`0.4`_ (2020-09-13)
~~~~~~~~~~~~~~~~~~~

- Fixed a grave bug where a position of ``110`` would be sorted before
  ``20`` for obvious reasons.
- Added a custom ``TreeNodeForeignKey.deconstruct`` method to avoid
  migrations because of changing field types.
- Removed one case of unnecessary fumbling in ``Query``'s internals
  making things needlessly harder than they need to be. Made
  django-tree-queries compatible with Django's master branch.
- Removed Python 3.4 from the Travis CI job list.
- Dropped the conversion of primary keys to text on PostgreSQL. It's a
  documented constraint that django-tree-queries only supports integer
  primary keys, therefore the conversion wasn't necessary at all.
- Reverted to using integer arrays on PostgreSQL for ordering if
  possible instead of always converting everything to padded strings.


`0.3`_ (2018-11-15)
~~~~~~~~~~~~~~~~~~~

- Added a ``label_from_instance`` override to the form fields.
- Removed the limitation that nodes can only be ordered using an integer
  field within their siblings.
- Changed the representation of ``tree_path`` and ``tree_ordering`` used
  on MySQL/MariaDB and sqlite3. Also made it clear that the
  representation isn't part of the public interface of this package.


`0.2`_ (2018-10-04)
~~~~~~~~~~~~~~~~~~~

- Added an optional argument to ``TreeQuerySet.with_tree_fields()`` to
  allow reverting to a standard queryset (without tree fields).
- Added ``tree_queries.fields.TreeNodeForeignKey``,
  ``tree_queries.forms.TreeNodeChoiceField`` and
  ``tree_queries.forms.TreeNodeMultipleChoiceField`` with node depth
  visualization.
- Dropped Python 3.4 from the CI.


`0.1`_ (2018-07-30)
~~~~~~~~~~~~~~~~~~~

- Initial release!

.. _0.1: https://github.com/matthiask/django-tree-queries/commit/93d70046a2
.. _0.2: https://github.com/matthiask/django-tree-queries/compare/0.1...0.2
.. _0.3: https://github.com/matthiask/django-tree-queries/compare/0.2...0.3
.. _0.4: https://github.com/matthiask/django-tree-queries/compare/0.3...0.4
.. _0.5: https://github.com/matthiask/django-tree-queries/compare/0.4...0.5
.. _0.6: https://github.com/matthiask/django-tree-queries/compare/0.5...0.6
