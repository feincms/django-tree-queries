from unittest.mock import patch

import pytest
from django.contrib.admin.models import LogEntry
from django.contrib.admin.options import IncorrectLookupParameters
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission, User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import IntegrityError, models as django_models
from django.test import RequestFactory, TestCase

from testapp import models
from testapp.admin import ModelAdmin, StringOrderedModelAdmin, UnorderedModelAdmin
from tree_queries.admin import (
    MOVE_POSITIONS,
    MOVE_POSITIONS_PARENT_ONLY,
    AncestorFilter,
    MoveNodeForm,
    collect_tree_rules,
)


class TreeAdminTestCase(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.site = AdminSite()

        # Create superuser for admin access
        self.user = User.objects.create_superuser("admin", "admin@test.com", "password")

        # Set up test tree structure with ordering
        self.root = models.Model.objects.create(name="root", order=10)
        self.child1 = models.Model.objects.create(
            name="child1", parent=self.root, order=10
        )
        self.child2 = models.Model.objects.create(
            name="child2", parent=self.root, order=20
        )
        self.grandchild = models.Model.objects.create(
            name="grandchild", parent=self.child1, order=10
        )

        # Set up unordered tree structure
        self.unordered_root = models.UnorderedModel.objects.create(name="root")
        self.unordered_child = models.UnorderedModel.objects.create(
            name="child", parent=self.unordered_root
        )

    def setup_request(self, request):
        """Set up request with proper middleware for messages and sessions."""
        # Set up session
        middleware = SessionMiddleware(lambda r: None)
        middleware.process_request(request)
        request.session.save()

        # Set up messages
        request._messages = FallbackStorage(request)
        request.user = self.user
        return request

    def test_position_field_configuration(self):
        """Test different position field configurations."""
        # Model with position field
        admin = ModelAdmin(models.Model, self.site)
        assert admin.position_field == "order"
        assert admin.position_field

        # Model without position field
        admin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        assert admin.position_field is None
        assert not admin.position_field

    def test_move_positions_with_ordering(self):
        """Test available move positions when ordering is controllable."""
        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.get("/")
        request.user = self.user

        # Should show all positions
        move_column_html = admin.move_column(self.child1)

        for key in MOVE_POSITIONS:
            assert f'value="{key}"' in move_column_html

    def test_move_positions_without_ordering(self):
        """Test available move positions when ordering is not controllable."""
        admin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        request = self.factory.get("/")
        request.user = self.user

        # Should show only parent-only positions
        move_column_html = admin.move_column(self.unordered_child)

        for key in MOVE_POSITIONS_PARENT_ONLY:
            assert f'value="{key}"' in move_column_html

        # Should not show sibling positions
        assert 'value="before"' not in move_column_html
        assert 'value="after"' not in move_column_html

        # Should show "move to root" button for child nodes in models without ordering
        assert "move-to-root" in move_column_html

        # But root nodes should NOT show the "move to root" button
        root_move_column_html = admin.move_column(self.unordered_root)
        assert "move-to-root" not in root_move_column_html

    def test_tree_admin_context(self):
        """Test the context provided to JavaScript."""
        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.get("/")
        request.user = self.user

        context = admin.tree_admin_context(request)
        assert context["initiallyCollapseDepth"] == 1

        # Test without ordering
        admin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        context = admin.tree_admin_context(request)
        assert context["initiallyCollapseDepth"] == 1

    def test_move_node_form_with_ordering(self):
        """Test move node form validation with ordering field."""
        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.post(
            "/admin/testapp/model/move-node/",
            {
                "move": self.grandchild.pk,
                "relative_to": self.child2.pk,
                "position": "before",
            },
        )
        request.user = self.user

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        assert form.is_valid()

        # Test all valid positions
        for position in MOVE_POSITIONS:
            form = MoveNodeForm(
                {
                    "move": self.grandchild.pk,
                    "relative_to": self.child2.pk,
                    "position": position,
                },
                modeladmin=admin,
                request=request,
            )
            assert form.is_valid(), f"Position {position} should be valid"

    def test_move_node_form_without_ordering(self):
        """Test move node form validation without ordering field."""
        admin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        request = self.factory.post(
            "/admin/testapp/unorderedmodel/move-node/",
            {
                "move": self.unordered_child.pk,
                "relative_to": self.unordered_root.pk,
                "position": "child",
            },
        )
        request.user = self.user

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        assert form.is_valid()

        # Test only valid positions for unordered model
        for position in MOVE_POSITIONS_PARENT_ONLY:
            form = MoveNodeForm(
                {
                    "move": self.unordered_child.pk,
                    "relative_to": self.unordered_root.pk,
                    "position": position,
                },
                modeladmin=admin,
                request=request,
            )
            assert form.is_valid(), f"Position {position} should be valid"

        # Test invalid positions for unordered model
        form = MoveNodeForm(
            {
                "move": self.unordered_child.pk,
                "relative_to": self.unordered_root.pk,
                "position": "before",
            },
            modeladmin=admin,
            request=request,
        )
        assert not form.is_valid()

        # Test that "root" is valid without relative_to
        form = MoveNodeForm(
            {"move": self.unordered_child.pk, "position": "root"},
            modeladmin=admin,
            request=request,
        )
        assert form.is_valid()

        # Test that "root" is also valid with relative_to (for backward compatibility)
        form = MoveNodeForm(
            {
                "move": self.unordered_child.pk,
                "relative_to": self.unordered_root.pk,
                "position": "root",
            },
            modeladmin=admin,
            request=request,
        )
        assert form.is_valid()

        # Test that non-root positions require relative_to
        form = MoveNodeForm(
            {"move": self.unordered_child.pk, "position": "child"},
            modeladmin=admin,
            request=request,
        )
        assert not form.is_valid()

    def test_changelist_ordering_is_depth_first(self):
        """The changelist shows the tree depth-first, not by ``Meta.ordering``."""
        # Ordering by "order" alone would put the grandchild first
        models.Model.objects.filter(pk=self.grandchild.pk).update(order=1)

        modeladmin = ModelAdmin(models.Model, self.site)
        request = self.setup_request(self.factory.get("/"))
        changelist = modeladmin.get_changelist_instance(request)

        assert [obj.name for obj in changelist.get_queryset(request)] == [
            "root",
            "child1",
            "grandchild",
            "child2",
        ]

    def test_changelist_ordering_without_position_field(self):
        """Models without a position field are shown depth-first too."""
        other = models.UnorderedModel.objects.create(name="other")
        models.UnorderedModel.objects.create(name="other child", parent=other)

        modeladmin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        request = self.setup_request(self.factory.get("/"))
        changelist = modeladmin.get_changelist_instance(request)

        assert [obj.name for obj in changelist.get_queryset(request)] == [
            "root",
            "child",
            "other",
            "other child",
        ]

    def test_ancestor_filter_uses_admin_queryset(self):
        """AncestorFilter neither lists nor accepts nodes hidden in the admin."""
        child2 = self.child2

        class RestrictedAdmin(ModelAdmin):
            list_filter = [AncestorFilter]

            def get_queryset(self, request):
                return super().get_queryset(request).exclude(pk=child2.pk)

        admin = RestrictedAdmin(models.Model, self.site)
        request = self.setup_request(self.factory.get("/"))
        cl = admin.get_changelist_instance(request)
        (spec,) = cl.filter_specs
        assert [pk for pk, _label in spec.lookup_choices] == [
            self.root.pk,
            self.child1.pk,
        ]

        request = self.setup_request(self.factory.get("/", {"ancestor": child2.pk}))
        with pytest.raises(IncorrectLookupParameters):
            admin.get_changelist_instance(request)

        request = self.setup_request(
            self.factory.get("/", {"ancestor": self.child1.pk})
        )
        cl = admin.get_changelist_instance(request)
        assert list(cl.queryset) == [self.child1, self.grandchild]

    def test_admin_checks_pass(self):
        """The tree ordering doesn't trip up the admin checks (admin.E033)."""
        assert ModelAdmin(models.Model, self.site).check() == []

    def test_explicit_ordering_wins(self):
        """An ordering set on the ``ModelAdmin`` is used as-is."""

        class OrderedByNameAdmin(ModelAdmin):
            ordering = ["-name"]

        modeladmin = OrderedByNameAdmin(models.Model, self.site)
        request = self.setup_request(self.factory.get("/"))
        changelist = modeladmin.get_changelist_instance(request)

        assert [obj.name for obj in changelist.get_queryset(request)] == [
            "root",
            "grandchild",
            "child2",
            "child1",
        ]

    def test_sorting_by_column_wins(self):
        """Clicking a column header sorts the changelist by that column."""
        modeladmin = ModelAdmin(models.Model, self.site)
        request = self.setup_request(self.factory.get("/"))
        columns = modeladmin.get_changelist_instance(request).list_display

        request = self.setup_request(
            self.factory.get("/", {"o": str(columns.index("name"))})
        )
        changelist = modeladmin.get_changelist_instance(request)

        assert [obj.name for obj in changelist.get_queryset(request)] == [
            "child1",
            "child2",
            "grandchild",
            "root",
        ]


class MoveOperationTestCase(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.site = AdminSite()

        self.user = User.objects.create_superuser("admin", "admin@test.com", "password")

        # Create test tree with ordering
        self.root = models.Model.objects.create(name="root", order=10)
        self.child1 = models.Model.objects.create(
            name="child1", parent=self.root, order=10
        )
        self.child2 = models.Model.objects.create(
            name="child2", parent=self.root, order=20
        )
        self.child3 = models.Model.objects.create(
            name="child3", parent=self.root, order=30
        )

    def setup_request(self, request):
        """Set up request with proper middleware for messages and sessions."""
        # Set up session
        middleware = SessionMiddleware(lambda r: None)
        middleware.process_request(request)
        request.session.save()

        # Set up messages
        request._messages = FallbackStorage(request)
        request.user = self.user
        return request

    def test_move_before(self):
        """Test moving a node before another sibling."""
        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.post("/test/")
        request.user = self.user

        form = MoveNodeForm(
            {
                "move": self.child3.pk,
                "relative_to": self.child1.pk,
                "position": "before",
            },
            modeladmin=admin,
            request=request,
        )

        # Verify form is valid
        assert form.is_valid()

        # Test the move logic directly
        move = form.cleaned_data["move"]
        relative_to = form.cleaned_data["relative_to"]
        form.cleaned_data["position"]

        # Simulate the move logic
        move.parent = relative_to.parent
        position_field = admin.position_field
        siblings_qs = relative_to.__class__._default_manager.filter(
            parent=relative_to.parent
        )
        siblings_qs.filter(**{
            f"{position_field}__gte": getattr(relative_to, position_field)
        }).update(**{position_field: django_models.F(position_field) + 10})
        setattr(move, position_field, getattr(relative_to, position_field))
        move.save()

        # Refresh from database
        self.child3.refresh_from_db()
        self.child1.refresh_from_db()

        # child3 should now have the same order as child1 originally had
        assert self.child3.order == 10

    def test_move_after(self):
        """Test moving a node after another sibling."""
        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.post(
            "/admin/testapp/model/move-node/",
            {
                "move": self.child1.pk,
                "relative_to": self.child2.pk,
                "position": "after",
            },
        )
        request = self.setup_request(request)

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        result = form.process()

        assert result == "ok"

        # Refresh from database
        self.child1.refresh_from_db()

        # child1 should now be positioned after child2
        assert self.child1.order == 30  # child2.order + 10

    def test_move_first_child(self):
        """Test moving a node as first child."""
        # Create a new node to move
        new_child = models.Model.objects.create(name="new_child", order=100)

        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.post(
            "/admin/testapp/model/move-node/",
            {
                "move": new_child.pk,
                "relative_to": self.root.pk,
                "position": "first-child",
            },
        )
        request = self.setup_request(request)

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        result = form.process()

        assert result == "ok"

        # Refresh from database
        new_child.refresh_from_db()

        # Should be child of root and have order 10 (first position)
        assert new_child.parent == self.root
        assert new_child.order == 10

    def move_node(self, admin, **data):
        """POST a move to the admin's move view, return (response text, messages)"""
        request = self.setup_request(self.factory.post("/", data))
        response = admin.move_node_view(request)
        return response.content.decode(), [str(m) for m in request._messages]

    def test_move_violating_unique_constraint(self):
        """StringOrderedModel's names are unique below the same parent"""
        parent1 = models.StringOrderedModel.objects.create(name="parent1")
        parent2 = models.StringOrderedModel.objects.create(name="parent2")
        node = models.StringOrderedModel.objects.create(name="node", parent=parent1)
        models.StringOrderedModel.objects.create(name="node", parent=parent2)

        result, messages = self.move_node(
            StringOrderedModelAdmin(models.StringOrderedModel, self.site),
            move=node.pk,
            relative_to=parent2.pk,
            position="child",
        )
        assert result == "error"
        assert messages == ["'node' cannot be moved to this location."]
        node.refresh_from_db()
        assert node.parent == parent1

    def test_failed_move_does_not_shift_siblings(self):
        with (
            patch.object(models.Model, "save", side_effect=IntegrityError),
        ):
            result, _messages = self.move_node(
                ModelAdmin(models.Model, self.site),
                move=self.child2.pk,
                relative_to=self.child1.pk,
                position="before",
            )
        assert result == "error"
        self.child1.refresh_from_db()
        assert self.child1.order == 10

    def test_move_before_position_zero(self):
        """Siblings may have position 0, the default value of many fields"""
        for model, field in [
            (models.Model, "order"),
            (models.OrderedModel, "position"),
        ]:
            for position in ("first-child", "before"):
                with self.subTest(model=model, position=position):
                    parent = model.objects.create(name="parent", **{field: 100})
                    first = model.objects.create(name="first", parent=parent)
                    model.objects.filter(pk=first.pk).update(**{field: 0})
                    model.objects.create(name="second", parent=parent, **{field: 5})
                    node = model.objects.create(name="node", **{field: 200})

                    admin = ModelAdmin(model, self.site)
                    admin.position_field = field
                    result, _messages = self.move_node(
                        admin,
                        move=node.pk,
                        relative_to=(first if position == "before" else parent).pk,
                        position=position,
                    )
                    assert result == "ok"
                    children = parent.children.order_by(field)
                    assert [c.name for c in children] == ["node", "first", "second"]
                    assert len({getattr(c, field) for c in children}) == 3

    def test_move_is_logged(self):
        self.move_node(
            ModelAdmin(models.Model, self.site),
            move=self.child2.pk,
            relative_to=self.child1.pk,
            position="before",
        )
        entry = LogEntry.objects.get()
        assert entry.user == self.user
        assert entry.object_id == str(self.child2.pk)
        assert entry.get_change_message() == "Changed parent and order."

    def test_move_last_child(self):
        """Test moving a node as last child."""
        # root already has child1 (order 10) and child2 (order 20); new_child
        # must end up ordered after both of them, not before (regression
        # test: "last-child" used to reset position to 0, which put the node
        # first instead of last for models without OrderableTreeNode-style
        # auto-positioning on save()).
        new_child = models.Model.objects.create(name="new_child", order=100)

        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.post(
            "/admin/testapp/model/move-node/",
            {
                "move": new_child.pk,
                "relative_to": self.root.pk,
                "position": "last-child",
            },
        )
        request = self.setup_request(request)

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        result = form.process()

        assert result == "ok"

        # Refresh from database
        new_child.refresh_from_db()

        # Should be child of root, ordered after the pre-existing children
        assert new_child.parent == self.root
        assert list(
            models.Model.objects
            .filter(parent=self.root)
            .order_by("order")
            .values_list("name", flat=True)
        ) == ["child1", "child2", "child3", "new_child"]

    def test_move_to_root_with_ordering(self):
        """
        Moving a node to root on a model with a position_field must append
        it after existing root-level siblings, not reset its position to 0
        (regression test, see test_move_last_child).
        """
        models.Model.objects.create(name="other_root", order=20)

        admin = ModelAdmin(models.Model, self.site)
        request = self.factory.post(
            "/admin/testapp/model/move-node/",
            {
                "move": self.child1.pk,
                "position": "root",
            },
        )
        request = self.setup_request(request)

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        result = form.process()

        assert result == "ok"

        self.child1.refresh_from_db()
        assert self.child1.parent is None
        assert list(
            models.Model.objects
            .filter(parent=None)
            .order_by("order")
            .values_list("name", flat=True)
        ) == ["root", "other_root", "child1"]

    def test_move_to_root_without_ordering(self):
        """Test moving a node to root level when no ordering is available."""
        # Use unordered model
        root = models.UnorderedModel.objects.create(name="root")
        child = models.UnorderedModel.objects.create(name="child", parent=root)

        admin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        request = self.factory.post(
            "/admin/testapp/unorderedmodel/move-node/",
            {
                "move": child.pk,
                "position": "root",  # No relative_to needed for root moves
            },
        )
        request = self.setup_request(request)

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        result = form.process()

        assert result == "ok"

        # Refresh from database
        child.refresh_from_db()

        # Should now be at root level
        assert child.parent is None

    def test_move_as_child_without_ordering(self):
        """Test moving a node as child when no ordering is available."""
        root1 = models.UnorderedModel.objects.create(name="root1")
        root2 = models.UnorderedModel.objects.create(name="root2")
        child = models.UnorderedModel.objects.create(name="child", parent=root1)

        admin = UnorderedModelAdmin(models.UnorderedModel, self.site)
        request = self.factory.post(
            "/admin/testapp/unorderedmodel/move-node/",
            {"move": child.pk, "relative_to": root2.pk, "position": "child"},
        )
        request = self.setup_request(request)

        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        result = form.process()

        assert result == "ok"

        # Refresh from database
        child.refresh_from_db()

        # Should now be child of root2
        assert child.parent == root2

    def test_is_valid_move(self):
        """TreeAdmin.is_valid_move receives the new location and can veto moves."""
        calls = []

        class RestrictedAdmin(ModelAdmin):
            def is_valid_move(self, request, node, *, parent, after):
                calls.append((node, parent, after))
                # No new root nodes
                return parent is not None

        admin = RestrictedAdmin(models.Model, self.site)

        def move(**data):
            request = self.setup_request(
                self.factory.post("/admin/testapp/model/move-node/", data)
            )
            return MoveNodeForm(request.POST, modeladmin=admin, request=request)

        root, child1, child2, child3 = self.root, self.child1, self.child2, self.child3

        form = move(move=child2.pk, position="root")
        assert form.process() == "error"
        assert calls[-1] == (child2, None, root)
        assert [str(m) for m in form.request._messages] == [
            "Invalid node move request.",
            "'child2' cannot be moved to this location.",
        ]

        form = move(move=child2.pk, relative_to=root.pk, position="after")
        assert form.process() == "error"
        assert calls[-1] == (child2, None, root)

        form = move(move=child3.pk, relative_to=child1.pk, position="before")
        assert form.is_valid()
        assert calls[-1] == (child3, root, None)

        form = move(move=child3.pk, relative_to=child2.pk, position="before")
        assert form.is_valid()
        assert calls[-1] == (child3, root, child1)

        form = move(move=child1.pk, relative_to=root.pk, position="last-child")
        assert form.is_valid()
        assert calls[-1] == (child1, root, child3)

        form = move(move=child2.pk, relative_to=child1.pk, position="first-child")
        assert form.process() == "ok"
        assert calls[-1] == (child2, child1, None)

        child2.refresh_from_db()
        assert child2.parent == child1

    def test_move_requires_change_permission(self):
        """Moving requires change permission on the node and its new parent."""
        staff = User.objects.create_user("staff", "staff@test.com", "pw", is_staff=True)
        staff.user_permissions.add(
            Permission.objects.get(codename="view_model"),
            Permission.objects.get(codename="change_model"),
        )
        self.client.force_login(staff)

        response = self.client.post(
            "/admin/testapp/model/move-node/",
            {
                "move": self.child1.pk,
                "relative_to": self.child2.pk,
                "position": "last-child",
            },
        )
        assert response.content == b"ok"
        self.child1.refresh_from_db()
        assert self.child1.parent == self.child2

        staff.user_permissions.remove(Permission.objects.get(codename="change_model"))
        response = self.client.post(
            "/admin/testapp/model/move-node/",
            {
                "move": self.child1.pk,
                "relative_to": self.root.pk,
                "position": "last-child",
            },
        )
        assert response.content == b"error"
        self.child1.refresh_from_db()
        assert self.child1.parent == self.child2

        child3 = self.child3

        class RestrictedAdmin(ModelAdmin):
            def has_change_permission(self, request, obj=None):
                # Nothing below child3 may be changed
                return obj != child3

        admin = RestrictedAdmin(models.Model, self.site)
        request = self.setup_request(
            self.factory.post(
                "/admin/testapp/model/move-node/",
                {
                    "move": self.child2.pk,
                    "relative_to": self.child3.pk,
                    "position": "last-child",
                },
            )
        )
        form = MoveNodeForm(request.POST, modeladmin=admin, request=request)
        assert form.process() == "error"
        assert [str(m) for m in request._messages] == [
            "Invalid node move request.",
            "You do not have permission to move 'child2' to this location.",
        ]
        self.child2.refresh_from_db()
        assert self.child2.parent == self.root

    def test_move_requires_visible_new_parent(self):
        """Moving next to a node doesn't put the node below a hidden parent."""
        root = self.root

        class SubtreeAdmin(ModelAdmin):
            def get_queryset(self, request):
                # The user only sees the subtree below root
                return super().get_queryset(request).exclude(pk=root.pk)

        admin = SubtreeAdmin(models.Model, self.site)
        for position in ["before", "after"]:
            request = self.setup_request(
                self.factory.post("/admin/testapp/model/move-node/", {})
            )
            form = MoveNodeForm(
                {
                    "move": self.child1.pk,
                    "relative_to": self.child2.pk,
                    "position": position,
                },
                modeladmin=admin,
                request=request,
            )
            assert form.process() == "error"
            assert [str(m) for m in request._messages] == [
                "Invalid node move request.",
                "You do not have permission to move 'child1' to this location.",
            ]

        # Siblings below a visible parent may still be reordered
        visible = ModelAdmin(models.Model, self.site)
        request = self.setup_request(
            self.factory.post("/admin/testapp/model/move-node/", {})
        )
        form = MoveNodeForm(
            {
                "move": self.child1.pk,
                "relative_to": self.child2.pk,
                "position": "after",
            },
            modeladmin=visible,
            request=request,
        )
        assert form.process() == "ok"

    def test_is_valid_move_without_ordering(self):
        """Without position_field, after is always None."""
        calls = []

        class RestrictedAdmin(UnorderedModelAdmin):
            def is_valid_move(self, request, node, *, parent, after):
                calls.append((node, parent, after))
                return True

        admin = RestrictedAdmin(models.UnorderedModel, self.site)
        root = models.UnorderedModel.objects.create(name="root")
        child = models.UnorderedModel.objects.create(name="child", parent=root)
        other = models.UnorderedModel.objects.create(name="other")

        for data, expected in [
            ({"position": "root"}, (child, None, None)),
            ({"position": "child", "relative_to": other.pk}, (child, other, None)),
        ]:
            request = self.setup_request(
                self.factory.post("/admin/testapp/unorderedmodel/move-node/", {})
            )
            form = MoveNodeForm(
                {"move": child.pk, **data}, modeladmin=admin, request=request
            )
            assert form.is_valid()
            assert calls[-1] == expected


def _no_grandchildren(node, ancestors):
    return "Too deep." if len(ancestors) > 1 else None


def _no_root_named_root(node, ancestors):
    return "Root." if not ancestors and node.name == "root" else None


class TreeRulesTestCase(TreeAdminTestCase):
    def changelist(self, query=""):
        modeladmin = ModelAdmin(models.Model, self.site)
        request = self.setup_request(self.factory.get(f"/{query}"))
        response = modeladmin.changelist_view(request)
        response.render()
        return response.content.decode(), [str(m) for m in request._messages]

    def set_model_rules(self, rules):
        models.Model.tree_rules = rules
        self.addCleanup(delattr, models.Model, "tree_rules")

    def test_collect_tree_rules_walks_the_mro(self):
        class Mixin:
            tree_rules = [_no_root_named_root]

        class Node(Mixin):
            tree_rules = [_no_grandchildren, _no_root_named_root]

        assert collect_tree_rules(Node) == [_no_root_named_root, _no_grandchildren]
        assert collect_tree_rules(models.Model) == []

    def test_no_rules_no_marks(self):
        content, messages = self.changelist()
        assert "tree-rule-violation" not in content
        assert messages == []

    def test_offenders_are_marked_revealed_and_named(self):
        self.set_model_rules([_no_grandchildren])

        content, messages = self.changelist()

        assert content.count('class="tree-rule-violation"') == 1
        assert "data-tree-reveal" in content
        assert 'title="Too deep."' in content
        assert messages == [
            (
                "1 model doesn't fit its place in the tree, hover over its warning"
                " sign for details: grandchild"
            )
        ]

    def test_admin_rules_come_on_top_and_the_list_is_capped(self):
        self.set_model_rules([_no_grandchildren])
        ModelAdmin.tree_rules = [_no_root_named_root]
        ModelAdmin.tree_rules_listed = 1
        self.addCleanup(delattr, ModelAdmin, "tree_rules")
        self.addCleanup(delattr, ModelAdmin, "tree_rules_listed")

        content, messages = self.changelist()

        assert content.count('class="tree-rule-violation"') == 2
        assert messages == [
            (
                "2 models don't fit their place in the tree, hover over their"
                " warning signs for details: root and 1 more"
            )
        ]

    def test_nodes_without_their_ancestors_are_skipped(self):
        # As in a filtered, searched or paginated changelist.
        modeladmin = ModelAdmin(models.Model, self.site)
        request = self.setup_request(self.factory.get("/"))
        nodes = list(models.Model.objects.with_tree_fields().exclude(pk=self.child1.pk))

        modeladmin.check_tree_rules(request, nodes, [_no_grandchildren])

        assert not any(hasattr(node, "_tree_rule_violations") for node in nodes)
        assert list(request._messages) == []
