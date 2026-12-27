from dataclasses import dataclass
from typing import Dict, List, Optional, Any
from enum import Enum
import os
import json
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

from signalsets.loader import get_signalset_from_model_year

from .can_frame import CANPacket, CANFrameScanner, CANIDFormat
from .signals import Command, Enumeration, Scaling, SignalSet, Filter
from .repo_utils import extract_make_from_repo_name

# Cache directory for downloaded signal definitions
CACHE_DIR = Path(__file__).parent / ".cache"
SAEJ1979_URL = "https://raw.githubusercontent.com/OBDb/SAEJ1979/refs/heads/main/signalsets/v3/default.json"
NISSANINFINITI_URL = "https://raw.githubusercontent.com/OBDb/NissanInfiniti/refs/heads/main/signalsets/v3/default.json"

# Global registry cache by model year
MODEL_YEAR_REGISTRY_CACHE: Dict[int, 'CommandRegistry'] = {}

def _make_signalset_generic(json_data: str, header_override: str) -> str:
    """Remove 'rax' fields and enable agnostic protocol magtching on each command in the signalset."""
    data = json.loads(json_data)
    for command in data.get('commands', []):
        command.pop('rax', None)
        command['hdr'] = header_override
    return json.dumps(data)

def _load_standard_commands(json_data: str) -> List['Command']:
    return tuple(dict.fromkeys(
        SignalSet.from_json(_make_signalset_generic(json_data, header_override='7E0')).commands
        + SignalSet.from_json(_make_signalset_generic(json_data, header_override='DB33')).commands
        + SignalSet.from_json(_make_signalset_generic(json_data, header_override='686A')).commands
    ))

def _load_signalset(json_data: str, signal_type: str) -> List['Command']:
    if signal_type == "standard":
        return _load_standard_commands(json_data)
    return list(SignalSet.from_json(json_data).commands)

def _download(url: str, delays: tuple = (1, 4, 10)) -> str:
    """Download a signalset, trying again after each of the delays in seconds."""
    for delay in (*delays, None):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return response.read().decode('utf-8')
        except Exception as e:
            missing = isinstance(e, urllib.error.HTTPError) and e.code == 404
            if missing or delay is None:
                raise
            print(f"Warning: Could not download {url}: {e}. Trying again in {delay} seconds.")
            # Tests run in several processes, which would all ask again at once.
            time.sleep(delay + random.random())

def get_cached_signalset(url: str, cache_name: str, signal_type: str = "generic", optional: bool = False) -> List['Command']:
    """Generic function to fetch and cache signal definitions.

    Args:
        url: The URL to fetch the signalset from
        cache_name: The name for the cache file (without .json extension)
        signal_type: The type of signals ("standard" for standard commands, "generic" for others)
        optional: Whether the signalset may not exist, which returns no commands

    Returns:
        List of Command objects from the signalset

    Raises:
        RuntimeError: The signalset couldn't be downloaded and no copy is cached
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_file = CACHE_DIR / f"{cache_name}.json"

    try:
        # If cache exists and is less than 24 hours old, use it
        if cache_file.exists() and (time.time() - cache_file.stat().st_mtime) < 86400:
            return _load_signalset(cache_file.read_text(), signal_type)
    except Exception as e:
        print(f"Warning: Error reading {cache_name} cache: {e}")

    try:
        # With an old copy to use there's nothing to wait for
        json_data = _download(url, delays=()) if cache_file.exists() else _download(url)
    except Exception as e:
        # If we have a cache file, use it even if it's old
        if cache_file.exists():
            print(f"Warning: Could not download {cache_name}, using an old copy: {e}")
            return _load_signalset(cache_file.read_text(), signal_type)
        if optional and isinstance(e, urllib.error.HTTPError) and e.code == 404:
            return []
        raise RuntimeError(f"Could not download {cache_name} from {url}: {e}") from e

    # Another process may read the cache at any time, so it only ever sees a
    # whole file.
    partial = cache_file.with_name(f"{cache_file.name}.{os.getpid()}")
    partial.write_text(json_data)
    os.replace(partial, cache_file)
    return _load_signalset(json_data, signal_type)

def get_cached_saej1979_signals() -> List['Command']:
    """Fetch and cache the SAEJ1979 signal definitions."""
    return get_cached_signalset(SAEJ1979_URL, "saej1979_signals", "standard")

def get_cached_nissan_infiniti_signals() -> List['Command']:
    """Fetch and cache the Nissan/Infiniti signal definitions."""
    return get_cached_signalset(NISSANINFINITI_URL, "nissan_infiniti_signals", "standard")

class ServiceType(Enum):
    SERVICE_01 = 0x01
    SERVICE_21 = 0x21
    SERVICE_22 = 0x22

@dataclass
class CommandResponse:
    command: 'Command'
    data: bytes
    values: Dict[str, Any]

class CommandRegistry:
    def __init__(self, commands: List['Command']):
        self.commands = commands

        # Group commands by parameter for efficient lookup
        self.commands_by_id: Dict[str, Command] = {}
        self.commands_by_parameter = {}
        for cmd in commands:
            # Cast cmd.parameter.type.value from a hex string to an integer
            service_id = int(cmd.parameter.type.value, 16)
            param_key = (service_id, cmd.parameter.value)
            if param_key not in self.commands_by_parameter:
                self.commands_by_parameter[param_key] = []
            self.commands_by_parameter[param_key].append(cmd)
            self.commands_by_id[cmd.id] = cmd

    def identify_commands(self, packet: 'CANPacket') -> List[CommandResponse]:
        """Identify and parse commands from a CAN packet."""
        data = packet.data
        if not data:
            return []

        # First byte should be service response (service ID + 0x40)
        service_response = data[0]
        if service_response < 0x40:
            return []

        service = service_response - 0x40
        data = data[1:]  # Remove service byte

        if service == ServiceType.SERVICE_01.value:
            return self._extract_service_01_commands(packet.can_identifier, data)
        elif service == ServiceType.SERVICE_21.value:
            return self._extract_service_21_commands(packet.can_identifier, data)
        elif service == ServiceType.SERVICE_22.value:
            return self._extract_service_22_commands(packet.can_identifier, data)
        return []

    def _extract_service_22_commands(self, can_id: str, data: bytes) -> List[CommandResponse]:
        if not data or len(data) < 2:
            return []

        # Service 22 uses 2-byte PIDs
        pid = (data[0] << 8) | data[1]
        data = data[2:]  # Remove PID bytes

        param_key = (ServiceType.SERVICE_22.value, pid)
        # Prioritize the most recently-registered command by reversing the array.
        commands = reversed(self.commands_by_parameter.get(param_key, []))

        matched_commands = []
        matching_commands = []
        generic_commands = []

        for cmd in commands:
            if cmd.answers_on(can_id):
                matching_commands.append(cmd)
            elif cmd.receive_address is None:
                generic_commands.append(cmd)

        # Use the first matching command if available, otherwise use generic command
        if matching_commands:
            matched_commands = [matching_commands[0]]
        elif generic_commands:
            matched_commands = generic_commands

        if not matched_commands:
            return []

        values = {}
        remaining_data = data
        responses = []
        for matched_command in matched_commands:
            for signal in matched_command.signals:
                try:
                    if isinstance(signal.format, Scaling):
                        value = signal.format.decode_value(remaining_data)
                    elif isinstance(signal.format, Enumeration):
                        value = signal.format.decode_value(remaining_data)
                    values[signal.id] = value
                except Exception as e:
                    print(f"Error decoding signal {signal.id}: {e}")
            responses.append(CommandResponse(matched_command, remaining_data, values))

        return responses

    def _extract_service_21_commands(self, can_id: str, data: bytes) -> List[CommandResponse]:
        if not data:
            return []

        offset = data[0]
        data = data[1:]  # Remove offset byte

        param_key = (ServiceType.SERVICE_21.value, offset)
        # Prioritize the most recently-registered command by reversing the array.
        commands = reversed(self.commands_by_parameter.get(param_key, []))

        matched_commands = []
        matching_commands = []
        generic_commands = []

        for cmd in commands:
            if cmd.answers_on(can_id):
                matching_commands.append(cmd)
            elif cmd.receive_address is None:
                generic_commands.append(cmd)

        # Use the first matching command if available, otherwise use generic command
        if matching_commands:
            matched_commands = [matching_commands[0]]
        elif generic_commands:
            matched_commands = generic_commands

        if not matched_commands:
            return []

        values = {}
        remaining_data = data
        responses = []
        for matched_command in matched_commands:
            for signal in matched_command.signals:
                try:
                    if isinstance(signal.format, Scaling):
                        value = signal.format.decode_value(remaining_data)
                    elif isinstance(signal.format, Enumeration):
                        value = signal.format.decode_value(remaining_data)
                    values[signal.id] = value
                except Exception as e:
                    print(f"Error decoding signal {signal.id}: {e}")
            responses.append(CommandResponse(matched_command, remaining_data, values))

        return responses

    def _extract_service_01_commands(self, can_id: str, data: bytes) -> List[CommandResponse]:
        if not data:
            return []

        pid = data[0]
        data = data[1:]  # Remove PID byte

        param_key = (ServiceType.SERVICE_01.value, pid)
        # Prioritize the most recently-registered command by reversing the array.
        commands = reversed(self.commands_by_parameter.get(param_key, []))

        # Sort commands to prioritize those with a specific receive address matching the CAN ID
        # before falling back to commands without a receive address filter
        matching_commands = []
        generic_commands = []

        for cmd in commands:
            if cmd.answers_on(can_id):
                matching_commands.append(cmd)
            elif cmd.receive_address is None:
                generic_commands.append(cmd)

        # Use the first matching command if available, otherwise use generic command
        matched_command = None
        if matching_commands:
            matched_command = matching_commands[0]
        elif generic_commands:
            matched_command = generic_commands[0]

        if not matched_command:
            return []

        values = {}
        remaining_data = data
        for signal in matched_command.signals:
            try:
                if isinstance(signal.format, Scaling):
                    value = signal.format.decode_value(remaining_data)
                elif isinstance(signal.format, Enumeration):
                    value = signal.format.decode_value(remaining_data)
                values[signal.id] = value
            except Exception as e:
                print(f"Error decoding signal {signal.id}: {e}")

        return [CommandResponse(matched_command, remaining_data, values)]


def decode_obd_response(
        signalset: 'SignalSet',
        response_hex: str,
        can_id_format: CANIDFormat = CANIDFormat.ELEVEN_BIT,
        extended_addressing_enabled: Optional[bool] = None
        ) -> Dict[str, Any]:
    """Decode an OBD response using a signal set definition.

    Args:
        signalset: SignalSet instance containing signal definitions
        response_hex: Hex string of the OBD response

    Returns:
        Dictionary mapping signal IDs to their decoded values
    """
    # Get SAEJ1979 base signals and combine with provided signals
    saej1979_commands = get_cached_saej1979_signals()
    combined_commands = list(saej1979_commands) + list(signalset.commands)

    # Create command registry with combined commands
    registry = CommandRegistry(combined_commands)

    # Parse CAN frames from response
    scanner = CANFrameScanner.from_ascii_string(
        response_hex,
        can_id_format=can_id_format,
        extended_addressing_enabled=extended_addressing_enabled
    )
    if not scanner:
        raise ValueError(f"Could not parse response: {response_hex}")

    # Process each CAN packet
    results = {}
    for packet in scanner:
        # Identify and decode commands
        command_responses = registry.identify_commands(packet)

        # Collect all decoded signal values
        for response in command_responses:
            results.update(response.values)

    return results

def get_model_year_command_registry(model_year: int) -> 'CommandRegistry':
    """Get or create a cached CommandRegistry for a specific model year.

    This function is optimized to compute the registry only once per model year and
    reuse it for all subsequent calls, significantly improving performance for
    test suites running many tests for the same model year.

    Args:
        model_year: The vehicle model year to get a registry for

    Returns:
        CommandRegistry instance for the specified model year
    """
    # Check if we already have a cached registry for this model year
    if model_year in MODEL_YEAR_REGISTRY_CACHE:
        return MODEL_YEAR_REGISTRY_CACHE[model_year]

    try:
        # Get the appropriate signalset for this model year
        signalset_json = get_signalset_from_model_year(model_year)
        signalset = SignalSet.from_json(signalset_json)

        # Get SAE J1979 base signals (always first)
        saej1979_commands = get_cached_saej1979_signals()

        # Initialize the list with SAE J1979 commands
        combined_commands = list(saej1979_commands)

        # Extract the make from the repo name using our utility function
        make = extract_make_from_repo_name()

        # Check if the make is Nissan or Infiniti and add those commands
        if make and isinstance(make, str) and make.lower() in ['nissan', 'infiniti']:
            nissan_infiniti_commands = get_cached_nissan_infiniti_signals()
            combined_commands.extend(nissan_infiniti_commands)
            print(f"Added Nissan/Infiniti signals for {make} vehicle")

        # Check if the model-specific signalset is empty and we need to use the make repo
        if not signalset.commands:
            if make and isinstance(make, str):
                # Try to fetch the make's signalset as a fallback
                make_url = f"https://raw.githubusercontent.com/OBDb/{make}/refs/heads/main/signalsets/v3/default.json"
                make_commands = get_cached_signalset(make_url, f"{make.lower()}_signals", optional=True)
                if make_commands:
                    signalset = SignalSet(commands=tuple(make_commands))
                    print(f"Using {make} signals for model year {model_year}")

        # Add model-specific or make-specific signals to the combined commands
        combined_commands.extend(list(signalset.commands))

        # Filter combined_commands by each command's optional .filter property.
        if model_year is not None:
            filtered_commands = []
            for cmd in combined_commands:
                if cmd.filter is None or cmd.filter.matches(model_year):
                    filtered_commands.append(cmd)
            combined_commands = filtered_commands

        # Create and cache the registry
        registry = CommandRegistry(combined_commands)
        MODEL_YEAR_REGISTRY_CACHE[model_year] = registry

        return registry
    except Exception as e:
        raise ValueError(f"Failed to create CommandRegistry for model year {model_year}: {str(e)}")
