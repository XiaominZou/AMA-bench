import re


def extract_final_answer(response: str) -> str:
    """Extract the final answer from model response.

    Args:
        response: Raw model response

    Returns:
        Extracted answer string
    """
    marker_patterns = [
        r"###\s*Answer\s*\d*\s*:\s*(.+)",
        r"##\s*Answer\s*\d*\s*:\s*(.+)",
        r"#\s*Answer\s*\d*\s*:\s*(.+)",
        r"Answer\s*\d*\s*:\s*(.+)",
    ]
    for pattern in marker_patterns:
        match = re.search(pattern, response, re.IGNORECASE | re.DOTALL)
        if not match:
            continue
        answer = match.group(1).strip()
        answer = answer.split('\n')[0].strip()
        answer = answer.strip("` ").strip()
        if answer:
            return answer

    # If no marker found, return the original response
    return response.strip()
