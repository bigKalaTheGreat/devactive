import ast
import operator
import re


class CalculatorTool:
    """
    Safe mathematical calculator for DevActive.

    Supported:
        +   addition
        -   subtraction
        *   multiplication
        /   division
        //  floor division
        %   modulo
        **  exponentiation
        ()  parentheses
    """

    MAX_EXPRESSION_LENGTH = 500
    MAX_POWER = 1000

    _binary_operators = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }

    _unary_operators = {
        ast.UAdd: operator.pos,
        ast.USub: operator.neg,
    }

    def calculate(self, expression: str):
        """
        Safely evaluate a mathematical expression.
        """

        if not isinstance(expression, str):
            raise ValueError("Expression must be a string.")

        expression = self._clean_expression(expression)

        if not expression:
            raise ValueError(
                "No mathematical expression was provided."
            )

        if len(expression) > self.MAX_EXPRESSION_LENGTH:
            raise ValueError(
                "The mathematical expression is too long."
            )

        self._validate_characters(expression)

        try:
            tree = ast.parse(
                expression,
                mode="eval",
            )
        except SyntaxError as exc:
            raise ValueError(
                "Invalid mathematical expression."
            ) from exc

        result = self._evaluate(tree.body)

        return self._normalize_result(result)

    def _clean_expression(self, expression: str) -> str:
        """
        Convert common natural-language calculator requests
        into mathematical expressions.

        Examples:

            Calculate 25 * 40
            -> 25 * 40

            What is (10 + 5) * 3?
            -> (10 + 5) * 3

            compute 100 / 4
            -> 100 / 4
        """

        expression = expression.strip()

        # Remove trailing punctuation.
        expression = expression.rstrip("?.!").strip()

        prefixes = [
            "calculate ",
            "what is ",
            "what's ",
            "compute ",
            "solve ",
            "evaluate ",
        ]

        lowered = expression.lower()

        for prefix in prefixes:
            if lowered.startswith(prefix):
                expression = expression[len(prefix):].strip()
                break

        lowered = expression.lower()

        if lowered.startswith("the answer is "):
            expression = expression[14:].strip()

        return expression

    def _validate_characters(self, expression: str) -> None:
        """
        Only allow characters required for basic mathematics.

        This provides an additional security layer before
        AST evaluation.
        """

        allowed_pattern = r"^[0-9+\-*/%().\s]+$"

        if not re.fullmatch(
            allowed_pattern,
            expression,
        ):
            raise ValueError(
                "Only numbers, parentheses, and basic mathematical "
                "operators are supported."
            )

    def _evaluate(self, node):
        """
        Recursively evaluate approved AST nodes only.

        Function calls, variables, imports, attributes,
        strings, and arbitrary Python code are rejected.
        """

        # Numbers
        if isinstance(node, ast.Constant):

            if isinstance(node.value, bool):
                raise ValueError(
                    "Boolean values are not supported."
                )

            if isinstance(node.value, (int, float)):

                if isinstance(node.value, float):

                    if node.value != node.value:
                        raise ValueError(
                            "NaN is not supported."
                        )

                    if node.value in (
                        float("inf"),
                        float("-inf"),
                    ):
                        raise ValueError(
                            "Infinite values are not supported."
                        )

                return node.value

            raise ValueError(
                "Only numeric values are supported."
            )

        # Binary operations
        if isinstance(node, ast.BinOp):

            operator_function = self._binary_operators.get(
                type(node.op)
            )

            if operator_function is None:
                raise ValueError(
                    "This mathematical operator is not supported."
                )

            left = self._evaluate(node.left)
            right = self._evaluate(node.right)

            # Protect against extremely large exponent calculations.
            if isinstance(node.op, ast.Pow):

                if abs(right) > self.MAX_POWER:
                    raise ValueError(
                        "Exponent is too large."
                    )

                if left == 0 and right < 0:
                    raise ValueError(
                        "Division by zero."
                    )

            # Prevent division by zero.
            if isinstance(
                node.op,
                (
                    ast.Div,
                    ast.FloorDiv,
                    ast.Mod,
                ),
            ):
                if right == 0:
                    raise ValueError(
                        "Division by zero."
                    )

            try:
                return operator_function(
                    left,
                    right,
                )
            except (
                ArithmeticError,
                OverflowError,
            ) as exc:
                raise ValueError(
                    "The calculation could not be completed."
                ) from exc

        # Unary operations
        if isinstance(node, ast.UnaryOp):

            operator_function = self._unary_operators.get(
                type(node.op)
            )

            if operator_function is None:
                raise ValueError(
                    "This unary operator is not supported."
                )

            operand = self._evaluate(node.operand)

            try:
                return operator_function(operand)
            except (
                ArithmeticError,
                OverflowError,
            ) as exc:
                raise ValueError(
                    "The calculation could not be completed."
                ) from exc

        # Everything else is forbidden.
        raise ValueError(
            "Only basic mathematical expressions are supported."
        )

    def _normalize_result(self, result):
        """
        Clean numeric results before returning them.
        """

        if isinstance(result, float):

            if result != result:
                raise ValueError(
                    "Calculation produced NaN."
                )

            if result in (
                float("inf"),
                float("-inf"),
            ):
                raise ValueError(
                    "Calculation produced an infinite result."
                )

            if result.is_integer():
                return int(result)

        return result


calculator_tool = CalculatorTool()