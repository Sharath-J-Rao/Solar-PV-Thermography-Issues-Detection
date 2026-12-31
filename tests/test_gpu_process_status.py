from thermoai.gpu_process_status import parse_gpu_processes


def test_process_report_hides_paths_and_handles_wddm():
    xml = r"""<nvidia_smi_log><gpu><processes>
    <process_info><pid>42</pid><type>C</type><process_name>C:\Users\Private\python.exe</process_name><used_memory>1024 MiB</used_memory></process_info>
    <process_info><pid>44</pid><type>G</type><process_name>C:\Windows\explorer.exe</process_name><used_memory>N/A</used_memory></process_info>
    </processes></gpu></nvidia_smi_log>"""
    rows = parse_gpu_processes(xml)
    assert rows[0]["process_name"] == "python.exe"
    assert rows[0]["used_vram_mb"] == 1024
    assert rows[1]["used_vram_mb"] is None
