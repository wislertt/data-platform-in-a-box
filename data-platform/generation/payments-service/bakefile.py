from bake import Bakebook, command


class PaymentsServiceBakebook(Bakebook):
    """The payments simulator, a Go program that plays the business."""

    @command()
    def lint(self) -> None:
        """Does nothing yet: ticket 13 runs the Go checks here."""

    @command()
    def test(self) -> None:
        """Does nothing yet: ticket 13 runs the Go tests here."""


bakebook = PaymentsServiceBakebook()
