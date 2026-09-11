import asyncio
import contextlib
import itertools
from typing import override

from pydantic import BaseModel

from . import common


class CanGenerateFrame(BaseModel):
    """
    Protocol for objects that can generate a display frame.

    This protocol defines the interface for objects that can generate a display
    frame. It requires the implementation of the :meth:`_render` method, which
    is responsible for rendering the provided display frame. The `render` method
    is provided as a public interface to render a display frame, and it will
    create a new frame with default dimensions if no frame is provided.
    """

    model_config = common.FRAME_MODEL_CONFIG

    name: str
    """
    Name of the frame generator. This attribute is used to identify the frame
    generator and can be useful for debugging or logging purposes.
    """

    def context(self) -> contextlib.AbstractAsyncContextManager[None]:
        """
        Context manager for this frame generator instance.

        This allows a frame generator to start and stop any background tasks
        or resources it owns (for example, a periodic connectivity probe)
        that live independently of the per-cycle :meth:`update` call. Unlike
        :meth:`update`, which is invoked on every render cycle, this is
        entered once for the lifetime of the frame generator.

        The default implementation is a no-op; override it in subclasses that
        need to set up or tear down background tasks or resources.
        """

        @contextlib.asynccontextmanager
        async def _default_context():
            yield

        return _default_context()

    async def update(self):
        """
        Update the internal state of the frame generator.

        This is typically for the purpose of updating any dynamic content that
        may be displayed in the frame.
        """
        raise NotImplementedError("Subclasses must implement the update method.")

    def _render(self, *, frame: common.DisplayFrame):
        """
        Internal method to render the provided display frame.

        Args:
            frame (common.DisplayFrame): The display frame to be rendered.
        """
        raise NotImplementedError("Subclasses must implement the _render method.")

    def render(
        self, *, frame: common.DisplayFrame | None = None
    ) -> common.DisplayFrame:
        """
        Render a display frame. If no frame is provided, a new frame with default
        dimensions will be created.

        This method is not guaranteed to be safe; error handling is the
        responsibility of the caller.

        Parameters
        ----------
        frame : common.DisplayFrame | None, optional
            The display frame to be rendered. If None, a new frame will be created
            with default dimensions.

        Returns
        -------
        The result of the `_render` method, which is expected to be the rendered
        display frame.
        """
        if frame is None:
            frame = common.new_frame()

        self._render(frame=frame)

        return frame

    def compose(self, *others: "CanGenerateFrame", name: str) -> "CompositeFrame":
        """
        Compose this frame generator with other frame generators to create a
        composite frame generator.

        Parameters
        ----------
        *others : CanGenerateFrame
            Other frame generators to be composed with this one.

        Returns
        -------
        CompositeFrame
            A new composite frame generator that combines this generator with the
            provided others.
        """
        return CompositeFrame(members=[self, *others], name=name)

    def compose_flat(self, *others: "CanGenerateFrame", name: str) -> "CompositeFrame":
        """
        Compose this frame generator with other frame generators to create a
        composite frame generator, flattening any nested composite frames.

        Parameters
        ----------
        *others : CanGenerateFrame
            Other frame generators to be composed with this one.

        Returns
        -------
        CompositeFrame
            A new composite frame generator that combines this generator with the
            provided others, flattening any nested composite frames.
        """
        members = []

        for frame in itertools.chain([self], others):
            if isinstance(frame, CompositeFrame):
                members.extend(frame.members)
            else:
                members.append(frame)

        return CompositeFrame(members=members, name=name)


class CompositeFrame(CanGenerateFrame):
    """
    Protocol for objects that can generate a composite display frame.

    This protocol defines the interface for objects that can generate a composite
    display frame. It requires the implementation of the :meth:`_render` method,
    which is responsible for rendering the provided composite display frame.
    The `render` method is provided as a public interface to render a composite
    display frame, and it will create a new composite frame with default dimensions
    if no frame is provided.
    """

    model_config = common.FRAME_MODEL_CONFIG

    members: list[CanGenerateFrame]
    """
    List of members that can generate display frames. Each member must implement
    the :class:`CanGenerateFrame` protocol.
    """

    @override
    def context(self) -> contextlib.AbstractAsyncContextManager[None]:
        """
        Context manager for the composite frame generator.

        Enters the :meth:`context` of every member, so that background tasks
        or resources owned by composed frame generators are started and
        stopped alongside the composite's own lifecycle.
        """

        @contextlib.asynccontextmanager
        async def _composite_context():
            async with contextlib.AsyncExitStack() as stack:
                for member in self.members:
                    await stack.enter_async_context(member.context())
                yield

        return _composite_context()

    async def update(self):
        """
        Update the internal state of the composite frame generator.

        This method will call the `update` method of each member in the composite
        frame generator. It is typically used to update any dynamic content that
        may be displayed in the composite frame.
        """
        return await asyncio.gather(*(member.update() for member in self.members))

    @override
    def _render(self, *, frame: common.DisplayFrame):
        """
        Internal method to render the provided composite display frame.

        Parameters
        ----------
        frame : common.DisplayFrame
            The composite display frame to be rendered.
        """
        for member in self.members:
            member.render(frame=frame)
