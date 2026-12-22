from django.db import NotSupportedError, models
from django.db.models.sql.query import Query

from tree_queries.compiler import TreeQuery


def pk(of):
    """
    Returns the primary key of the argument if it is an instance of a model, or
    the argument as-is otherwise
    """
    return of.pk if hasattr(of, "pk") else of


class TreeManager(models.Manager):
    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.with_tree_fields() if self._with_tree_fields else queryset


class TreeQuerySet(models.QuerySet):
    def with_tree_fields(self, tree_fields=True):  # ruff: ignore[boolean-positional-parameter-default]
        """
        Requests tree fields on this queryset

        Pass ``False`` to revert to a queryset without tree fields.
        """
        queryset = self._chain()
        if tree_fields:
            queryset.query.__class__ = TreeQuery
            queryset.query._setup_query()
        elif isinstance(queryset.query, TreeQuery):
            queryset.query.remove_tree_annotations()
            queryset.query.__class__ = Query
        return queryset

    def without_tree_fields(self):
        """
        Requests no tree fields on this queryset
        """
        return self.with_tree_fields(tree_fields=False)

    def _combinator_query(self, combinator, *other_qs, all=False):  # ruff: ignore[builtin-parameter-shadowing]
        if any(isinstance(queryset.query, TreeQuery) for queryset in (self, *other_qs)):
            # The recursive CTE can only be added at the very start of a SQL
            # statement, not inside the compound statement which union() and
            # friends generate. Without this check the error is a confusing
            # syntax error from the database (or worse, a TypeError from
            # get_compiler()).
            raise NotSupportedError(
                f"{combinator}() is not supported for tree queries. Perform the"
                f" set operation on querysets without tree fields and add the"
                f" tree fields afterwards:"
                f" Model.objects.with_tree_fields().filter(pk__in=combined)"
            )
        return super()._combinator_query(combinator, *other_qs, all=all)

    def order_siblings_by(self, *order_by):
        """
        Sets TreeQuery sibling_order attribute

        Pass the names of model fields as a list of strings
        to order tree siblings by those model fields
        """
        queryset = self.with_tree_fields()
        queryset.query.sibling_order = order_by
        return queryset

    def tree_filter(self, *args, **kwargs):
        """
        Adds a filter to the TreeQuery rank_table_query

        Takes the same arguements as a Django QuerySet .filter()
        """
        queryset = self.with_tree_fields()
        queryset.query.rank_table_query = queryset.query.rank_table_query.filter(
            *args, **kwargs
        )
        return queryset

    def tree_exclude(self, *args, **kwargs):
        """
        Adds a filter to the TreeQuery rank_table_query

        Takes the same arguements as a Django QuerySet .exclude()
        """
        queryset = self.with_tree_fields()
        queryset.query.rank_table_query = queryset.query.rank_table_query.exclude(
            *args, **kwargs
        )
        return queryset

    def tree_fields(self, **tree_fields):
        queryset = self.with_tree_fields()

        # Validate that primary key field is not used
        # Using the pk field causes ambiguous column references in the SQL
        # See https://github.com/matthiask/django-tree-queries/issues/84
        pk_field_name = self.model._meta.pk.name
        for name, field_name in tree_fields.items():
            if name in {"tree_depth", "tree_path", "tree_ordering", "tree_pk"}:
                raise ValueError(f"The name '{name}' is reserved for the tree itself.")
            if field_name in {pk_field_name, "pk"}:
                raise ValueError(
                    f"Cannot use primary key field '{pk_field_name}' in tree_fields(). "
                    f"The primary key is already available in tree_path."
                )

        queryset.query.tree_fields = tree_fields
        queryset.query.add_tree_annotations()
        return queryset

    @classmethod
    def as_manager(cls, *, with_tree_fields=False):
        manager_class = TreeManager.from_queryset(cls)
        # Only used in deconstruct:
        manager_class._built_with_as_manager = True
        # Set attribute on class, not on the instance so that the automatic
        # subclass generation used e.g. for relations also finds this
        # attribute.
        manager_class._with_tree_fields = with_tree_fields
        return manager_class()

    as_manager.queryset_only = True

    def ancestors(self, of, *, include_self=False):
        """
        Returns ancestors of the given node ordered from the root of the tree
        towards deeper levels, optionally including the node itself
        """
        if not include_self and hasattr(of, "parent_id") and of.parent_id is None:
            # Node without parent cannot have ancestors.
            return self.none()

        if not hasattr(of, "tree_path"):
            # The filters of this queryset apply to the ancestors, not to the
            # node itself.
            queryset = self.__class__(self.model, using=self._db, hints=self._hints)
            of = queryset.with_tree_fields().get(pk=pk(of))

        ids = of.tree_path if include_self else of.tree_path[:-1]
        return (
            self
            .with_tree_fields()  # TODO tree fields not strictly required
            .filter(pk__in=ids)
            .order_by("tree_depth")
        )

    def descendants(self, of, *, include_self=False):
        """
        Returns descendants of the given node in depth-first order, optionally
        including and starting with the node itself
        """
        queryset = self.with_tree_fields().filter(tree_path__contains=pk(of))

        if not include_self:
            return queryset.exclude(pk=pk(of))
        return queryset
