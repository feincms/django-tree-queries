import json

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import ModelAdmin, SimpleListFilter, display, helpers
from django.contrib.admin.options import (
    IncorrectLookupParameters,
    csrf_protect_m,
)
from django.contrib.admin.views.main import ORDER_VAR, ChangeList
from django.core import checks
from django.core.exceptions import ValidationError
from django.db import IntegrityError, router, transaction
from django.db.models import F, Max, Min
from django.http import HttpResponse
from django.urls import path
from django.utils.html import format_html, format_html_join, mark_safe
from django.utils.translation import gettext, gettext_lazy as _, ngettext


__all__ = (
    "AncestorFilter",
    "TreeAdmin",
    "collect_tree_rules",
)


MOVE_POSITIONS = {
    "before": _("before"),
    "first-child": _("as first child"),
    "last-child": _("as last child"),
    "after": _("after"),
}

# Positions available when we don't control sibling ordering
MOVE_POSITIONS_PARENT_ONLY = {
    "child": _("as child"),
}


def collect_tree_rules(model):
    """
    Return the tree rules of ``model``, gathered along its MRO

    A tree rule checks a node's place in the tree: a callable
    ``rule(node, ancestors)`` returning a message when the node breaks it and
    ``None`` otherwise; ``ancestors`` runs from the root down to the node's
    parent. Models and their mixins declare theirs in a ``tree_rules`` list in
    their own class body, without repeating the rules of their bases, which
    are collected too -- base classes first::

        class Page(TreeNode, LanguageMixin):
            tree_rules = [menu_only_on_top_levels]

    ``TreeAdmin`` marks the changelist rows breaking a rule.
    """
    rules = []
    for cls in reversed(model.__mro__):
        for rule in cls.__dict__.get("tree_rules", ()):
            if rule not in rules:
                rules.append(rule)
    return rules


class TreeChangeList(ChangeList):
    """
    Changelist which shows the tree depth-first.

    The changelist is only useful if nodes appear directly below their parent:
    the indentation, the collapsing and the move actions all depend on it. The
    model's ``Meta.ordering`` (or the ``-pk`` fallback which Django adds when
    the ordering isn't deterministic) would produce a flat list, so the
    depth-first tree ordering wins over both. Ordering explicitly, either by
    setting ``ordering`` on the ``ModelAdmin`` or by clicking a column header,
    still works.
    """

    def get_ordering(self, request, queryset):
        if self.model_admin.get_ordering(request) or self.params.get(ORDER_VAR):
            return super().get_ordering(request, queryset)
        # tree_ordering is a tree field annotation; it cannot be used as
        # ``ModelAdmin.ordering`` since the admin checks and the related field
        # widgets only know about real model fields.
        return ["tree_ordering"]


class TreeAdmin(ModelAdmin):
    """
    Position field configuration. Set to the name of the field used for positioning
    siblings, or None if no position field exists or if positioning is not controllable.
    """

    position_field = None

    """
    ``ModelAdmin`` subclass for managing models using `django-tree-queries
    <https://github.com/matthiask/django-tree-queries>`_ trees.

    Shows the tree's hierarchy and adds a view to move nodes around. To use
    this class the three columns ``collapse_column``, ``indented_title`` and
    ``move_column`` should be added to subclasses ``list_display``::

        class NodeAdmin(TreeAdmin):
            list_display = [*TreeAdmin.list_display, ...]
            # This is the default:
            # list_display_links = ["indented_title"]

        admin.site.register(Node, NodeAdmin)
    """

    list_display = ["collapse_column", "indented_title", "move_column"]
    list_display_links = ["indented_title"]

    def check(self, **kwargs):
        errors = super().check(**kwargs)
        if "tree_queries" not in settings.INSTALLED_APPS:
            errors.append(
                checks.Error(
                    '"tree_queries" must be in INSTALLED_APPS.',
                    obj=self.__class__,
                    id="tree_queries.E001",
                )
            )
        return errors

    #: Tree rules checked in the changelist in addition to the model's own
    #: (``collect_tree_rules``). Prefer declaring rules on the model; these
    #: are for checks which only matter in this admin.
    tree_rules = []

    #: How many offending nodes the warning above the changelist names.
    tree_rules_listed = 10

    @csrf_protect_m
    def changelist_view(self, request, **kwargs):
        from js_asset import Script  # ruff: ignore[import-outside-top-level]

        response = super().changelist_view(request, **kwargs)
        if not hasattr(response, "context_data"):
            return response
        if "cl" in response.context_data and (rules := self.get_tree_rules(request)):
            self.check_tree_rules(
                request, response.context_data["cl"].result_list, rules
            )
        context = self.tree_admin_context(request)
        response.context_data["media"] += forms.Media(
            css={
                "all": [
                    "tree_queries/tree_admin.css",
                ]
            },
            js=[
                Script(
                    "tree_queries/tree_admin.js",
                    id="tree-admin-context",
                    **{"data-context": json.dumps(context)},
                ),
            ],
        )
        return response

    def tree_admin_context(self, request):
        return {
            "initiallyCollapseDepth": 1,
        }

    def get_changelist(self, request, **kwargs):
        return TreeChangeList

    def get_queryset(self, request):
        return self.model._default_manager.with_tree_fields()

    @display(description="")
    def collapse_column(self, instance):
        return format_html(
            '<div class="collapse-toggle collapse-hide" data-pk="{}" data-tree-depth="{}"></div>',
            instance.pk,
            instance.tree_depth,
        )

    def get_tree_rules(self, request):
        return [*collect_tree_rules(self.model), *self.tree_rules]

    def check_tree_rules(self, request, nodes, rules):
        """
        Run ``rules`` over ``nodes``, mark offenders and warn about them

        The rules only see what the changelist has loaded anyway, so checking
        costs no queries. A node whose ancestors aren't all loaded (a filtered,
        searched or paginated changelist) is skipped rather than judged on
        part of its path. Offenders get a warning sign next to their title and
        are expanded to, and a warning above the list names them.
        """
        nodes = list(nodes)
        by_pk = {node.pk: node for node in nodes}
        offenders = []
        for node in nodes:
            ancestors = []
            parent_id = node.parent_id
            while parent_id is not None:
                if (parent := by_pk.get(parent_id)) is None:
                    break
                ancestors.append(parent)
                parent_id = parent.parent_id
            else:
                ancestors.reverse()
                violations = [msg for rule in rules if (msg := rule(node, ancestors))]
                if violations:
                    node._tree_rule_violations = violations
                    offenders.append(node)

        if offenders:
            opts = self.model._meta
            listed = offenders[: self.tree_rules_listed]
            names = ", ".join(str(node) for node in listed)
            if len(offenders) > len(listed):
                names = gettext("{names} and {count} more").format(
                    names=names, count=len(offenders) - len(listed)
                )
            messages.warning(
                request,
                ngettext(
                    "%(count)s %(verbose_name)s doesn't fit its place in the"
                    " tree, hover over its warning sign for details: %(names)s",
                    "%(count)s %(verbose_name_plural)s don't fit their place in"
                    " the tree, hover over their warning signs for details:"
                    " %(names)s",
                    len(offenders),
                )
                % {
                    "count": len(offenders),
                    "verbose_name": opts.verbose_name,
                    "verbose_name_plural": opts.verbose_name_plural,
                    "names": names,
                },
            )

    def indented_title(self, instance, *, ellipsize=True):
        """
        Use Unicode box-drawing characters to visualize the tree hierarchy.
        """
        box_drawing = []
        for _i in range(instance.tree_depth - 1):
            box_drawing.append('<i class="l"></i>')
        if instance.tree_depth > 0:
            box_drawing.append('<i class="a"></i>')

        title = format_html(
            '<div class="box">'
            '<div class="box-drawing">{}</div>'
            '<div class="box-text{}" style="text-indent:{}px">{}</div>'
            "</div>",
            mark_safe("".join(box_drawing)),
            " ellipsize" if ellipsize else "",
            instance.tree_depth * 30,
            instance,
        )
        if violations := getattr(instance, "_tree_rule_violations", None):
            title = format_html(
                '<div class="tree-rule-violation" title="{}" data-tree-reveal>'
                '{}<span class="visually-hidden">{}</span></div>',
                " ".join(violations),
                title,
                format_html_join("", " {}", ((v,) for v in violations)),
            )
        return title

    indented_title.short_description = _("title")

    @admin.display(description=_("move"))
    def move_column(self, instance):
        """
        Show a ``move`` link which leads to a separate page where the move
        destination may be selected.
        """
        positions = (
            MOVE_POSITIONS if self.position_field else MOVE_POSITIONS_PARENT_ONLY
        )
        options = format_html_join(
            "", '<option value="{}">{}</option>', positions.items()
        )

        # Add "to root" button for models without controllable positioning
        # Only show for nodes that aren't already at root level
        root_button = ""
        if not self.position_field and instance.parent_id is not None:
            root_button = format_html(
                '<button class="move-to-root" type="button" data-pk="{}" title="{}">'
                '<span class="tree-icon"></span>'
                "</button>",
                instance.pk,
                _("Move '{}' to root level").format(instance),
            )

        return format_html(
            """\
<div class="move-controls">
<button class="move-cut" type="button" data-pk="{}" title="{}">
  <span class="tree-icon"></span>
</button>
{}
<select class="move-paste" data-pk="{}" title="{}">
  <option value="">---</option>
  {}
</select>
</div>
""",
            instance.pk,
            _("Move '{}' to a new location").format(instance),
            root_button,
            instance.pk,
            _("Choose new location"),
            options,
        )

    def is_valid_move(self, request, node, *, parent, after):
        """
        Return whether ``node`` may be moved to the given location

        ``parent`` is the parent ``node`` would have after the move, ``None``
        if it would become a root node. ``after`` is the sibling ``node``
        would be placed after, ``None`` if it would become the first child of
        ``parent`` (or the first root node). Without ``position_field`` the
        order of siblings isn't controllable and ``after`` is always ``None``.

        The default implementation allows all moves.
        """
        return True

    def get_urls(self):
        """
        Add our own ``move`` view.
        """

        return [
            path(
                "move-node/",
                self.admin_site.admin_view(self.move_node_view),
            ),
        ] + super().get_urls()

    def move_node_view(self, request):
        kw = {"request": request, "modeladmin": self}
        form = MoveNodeForm(request.POST, **kw)
        return HttpResponse(form.process())

    def action_form_view(self, request, obj, *, form_class, title):
        kw = {"request": request, "obj": obj, "modeladmin": self}
        form = form_class(request.POST if request.method == "POST" else None, **kw)
        if form.is_valid():
            return form.process()
        return self.render_action_form(request, form, title=title, obj=obj)

    def render_action_form(self, request, form, *, title, obj):
        adminform = helpers.AdminForm(
            form,
            [
                (None, {"fields": form.fields.keys()})
            ],  # list(self.get_fieldsets(request, obj)),
            {},  # self.get_prepopulated_fields(request, obj),
            (),  # self.get_readonly_fields(request, obj),
            model_admin=self,
        )
        media = self.media + adminform.media

        context = dict(
            self.admin_site.each_context(request),
            title=title,
            object_id=obj.pk,
            original=obj,
            adminform=adminform,
            errors=helpers.AdminErrorList(form, ()),
            preserved_filters=self.get_preserved_filters(request),
            media=media,
            is_popup=False,
            inline_admin_formsets=[],
            save_as_new=False,
            show_save_and_add_another=False,
            show_save_and_continue=False,
            show_delete=False,
        )

        response = self.render_change_form(
            request, context, add=False, change=True, obj=obj
        )

        # Suppress the rendering of the "save and add another" button.
        response.context_data["has_add_permission"] = False
        return response


class MoveNodeForm(forms.Form):
    def __init__(self, *args, **kwargs):
        self.modeladmin = kwargs.pop("modeladmin")
        self.request = kwargs.pop("request")
        super().__init__(*args, **kwargs)

        self.fields["move"] = forms.ModelChoiceField(
            queryset=self.modeladmin.get_queryset(self.request)
        )
        self.fields["relative_to"] = forms.ModelChoiceField(
            queryset=self.modeladmin.get_queryset(self.request), required=False
        )
        positions = (
            MOVE_POSITIONS
            if self.modeladmin.position_field
            else MOVE_POSITIONS_PARENT_ONLY
        )
        # Always allow "root" position even if not shown in dropdown (handled by separate button)
        all_choices = list(positions.items())
        if ("root", _("to root")) not in all_choices:
            all_choices.append(("root", _("to root")))

        self.fields["position"] = forms.ChoiceField(choices=all_choices)

    def clean(self):
        cleaned_data = super().clean()
        position = cleaned_data.get("position")
        relative_to = cleaned_data.get("relative_to")

        # relative_to is required for all positions except "root"
        if position != "root" and not relative_to:
            raise forms.ValidationError(
                _("A target node is required for this move position.")
            )

        move = cleaned_data.get("move")
        if move and position:
            parent, after = self._new_location(move, position, relative_to)
            if not self.modeladmin.has_change_permission(self.request, move) or (
                parent is not None and not self._may_move_into(parent)
            ):
                raise forms.ValidationError(
                    _(
                        "You do not have permission to move '{}' to this location."
                    ).format(move)
                )
            if not self.modeladmin.is_valid_move(
                self.request, move, parent=parent, after=after
            ):
                raise forms.ValidationError(
                    _("'{}' cannot be moved to this location.").format(move)
                )

        return cleaned_data

    def _may_move_into(self, parent):
        """
        Return whether the user may move nodes below ``parent``

        ``before`` and ``after`` take the parent of ``relative_to``, which
        doesn't come from the admin's queryset, so check that it's visible.
        """
        return (
            self.modeladmin.has_change_permission(self.request, parent)
            and self.modeladmin.get_queryset(self.request).filter(pk=parent.pk).exists()
        )

    def _new_location(self, move, position, relative_to):
        """
        Return the new parent of ``move`` and the sibling it will follow
        """
        if position == "root":
            parent = None
        elif position in {"first-child", "last-child", "child"}:
            parent = relative_to
        else:
            parent = relative_to.parent

        position_field = self.modeladmin.position_field
        if not position_field or position in {"first-child", "child"}:
            return parent, None
        if position == "after":
            return parent, relative_to

        siblings = (
            move.__class__._default_manager
            .filter(parent=parent)
            .exclude(pk=move.pk)
            .order_by(f"-{position_field}")
        )
        if position == "before":
            siblings = siblings.filter(**{
                f"{position_field}__lt": getattr(relative_to, position_field)
            })
        # "before": the previous sibling, "last-child" and "root": the last one
        return parent, siblings.first()

    def process(self):
        if not self.is_valid():
            messages.error(self.request, _("Invalid node move request."))
            for errors in self.errors.values():
                for error in errors:
                    messages.error(self.request, error)
            return "error"

        move = self.cleaned_data["move"]
        relative_to = self.cleaned_data["relative_to"]
        position = self.cleaned_data["position"]

        if position == "root":
            move.parent = None
            siblings_qs = move.__class__._default_manager.filter(parent=None)
        elif position in {"first-child", "last-child"} or position == "child":
            move.parent = relative_to
            siblings_qs = relative_to.children
        else:
            move.parent = relative_to.parent
            siblings_qs = relative_to.__class__._default_manager.filter(
                parent=relative_to.parent
            )

        try:
            # All fields of model are not in this form
            move.full_clean(exclude=[f.name for f in move._meta.get_fields()])
        except ValidationError as exc:
            messages.error(
                self.request,
                _("Error while validating the new position of '{}'.").format(move),
            )
            messages.error(self.request, str(exc))
            return "error"

        try:
            with transaction.atomic(using=router.db_for_write(type(move))):
                self._save_move(move, position, relative_to, siblings_qs)
                self._log_move(move)
        except IntegrityError:
            # E.g. a unique constraint which includes the parent
            messages.error(
                self.request, _("'{}' cannot be moved to this location.").format(move)
            )
            return "error"

        messages.success(
            self.request,
            _("Node '{}' has been moved to its new position.").format(move),
        )
        return "ok"

    def _log_move(self, move):
        fields = ["parent"]
        if self.modeladmin.position_field:
            fields.append(self.modeladmin.position_field)
        # Same format as ModelAdmin.construct_change_message()
        names = [str(move._meta.get_field(name).verbose_name) for name in fields]
        self.modeladmin.log_change(self.request, move, [{"changed": {"fields": names}}])

    def _save_move(self, move, position, relative_to, siblings_qs):
        """
        Make space between the siblings if necessary and save the moved node
        """
        position_field = self.modeladmin.position_field

        if position == "before" and position_field:
            siblings_qs.filter(**{
                f"{position_field}__gte": getattr(relative_to, position_field)
            }).update(**{position_field: F(position_field) + 10})
            # The siblings from here on have been moved to 10 or higher if the
            # position was 0. OrderableTreeNode.save() treats 0 as unset.
            setattr(move, position_field, getattr(relative_to, position_field) or 9)
            move.save()

        elif position == "after" and position_field:
            siblings_qs.filter(**{
                f"{position_field}__gt": getattr(relative_to, position_field)
            }).update(**{position_field: F(position_field) + 10})
            setattr(move, position_field, getattr(relative_to, position_field) + 10)
            move.save()

        elif position == "first-child" and position_field:
            first = siblings_qs.exclude(pk=move.pk).aggregate(m=Min(position_field))[
                "m"
            ]
            siblings_qs.update(**{position_field: F(position_field) + 10})
            # The first sibling is at first + 10 now
            setattr(
                move, position_field, 10 if first is None or first > 0 else first + 9
            )
            move.save()

        elif position == "last-child" and position_field:
            max_position = (
                siblings_qs.exclude(pk=move.pk).aggregate(m=Max(position_field))["m"]
                or 0
            )
            setattr(move, position_field, max_position + 10)
            move.save()

        elif position in {"child", "root"}:
            # Parent already set above, just save
            if position_field and position == "root":
                max_position = (
                    siblings_qs.exclude(pk=move.pk).aggregate(m=Max(position_field))[
                        "m"
                    ]
                    or 0
                )
                setattr(move, position_field, max_position + 10)
            move.save()

        else:  # pragma: no cover
            pass


class AncestorFilter(SimpleListFilter):
    """
    Only show the subtree of an ancestor

    By default, the first two levels are shown in the ``list_filter`` sidebar.
    This can be changed by setting the ``max_depth`` class attribute to a
    different value.

    Usage::

        class NodeAdmin(TreeAdmin):
            list_display = ("indented_title", "move_column", ...)
            list_filter = ("is_active", AncestorFilter, ...)

        admin.site.register(Node, NodeAdmin)
    """

    title = _("subtree")
    parameter_name = "ancestor"
    max_depth = 1

    def indent(self, depth):
        return mark_safe("&#x251c;" * depth)

    def __init__(self, request, params, model, model_admin):
        self.model_admin = model_admin
        super().__init__(request, params, model, model_admin)

    def lookups(self, request, model_admin):
        # Only offer the nodes the user sees in this admin
        nodes = model_admin.get_queryset(request).with_tree_fields()
        return [
            (node.pk, format_html("{} {}", self.indent(node.tree_depth), node))
            for node in nodes.filter(tree_depth__lte=self.max_depth)
        ]

    def queryset(self, request, queryset):
        if self.value():
            try:
                node = self.model_admin.get_queryset(request).get(pk=self.value())
            except (TypeError, ValueError, queryset.model.DoesNotExist) as exc:
                raise IncorrectLookupParameters() from exc
            return queryset.descendants(node, include_self=True)
        return queryset
