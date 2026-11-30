# Optional service: PJSIP/PJSUA and nlohmann-json are additional dependencies.
CXX ?= g++
ROOT := ../../..
TARGET := $(ROOT)/build/bin/ov_sip_gateway
CPPFLAGS += $(shell pkg-config --cflags libpjproject opus)
CXXFLAGS += -std=c++14 -O2 -g -Wall -Wextra -Wformat=2 -pthread
LDLIBS += $(shell pkg-config --libs --static libpjproject opus)

.PHONY: all test test-packetization test-fixed-ports test-rtcp-mux
# Integration suites share loopback ports and must never overlap under make -j.
.NOTPARALLEL: test-fixed-ports test-rtcp-mux
all: $(TARGET)
$(TARGET): gateway.cpp protocol.hpp lines.hpp media_source.hpp gateway_runtime.hpp packetization.hpp media_diagnostics.hpp
	mkdir -p $(dir $@)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) gateway.cpp -o $@ $(LDFLAGS) $(LDLIBS)
test: protocol_test
	./protocol_test
protocol_test: protocol_test.cpp protocol.hpp lines.hpp media_source.hpp
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) protocol_test.cpp -o $@
packetization_probe: packetization_probe.cpp packetization.hpp
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) packetization_probe.cpp -o $@ $(LDFLAGS) $(LDLIBS)
test-packetization: packetization_probe
	python3 packetization_test.py --probe ./packetization_probe
test-fixed-ports: $(TARGET)
	python3 fixed_ports_test.py --gateway $(TARGET)
test-rtcp-mux: $(TARGET)
	python3 rtcp_mux_test.py --gateway $(TARGET)
