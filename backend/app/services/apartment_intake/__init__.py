"""Apartments WhatsApp groups: from a message to the right apartment.

``feed``     copies the groups' messages and files out of the listener
``reader``   the model: what kind of message, amount, vendor, date, address
``matcher``  code: which apartment, and how sure that is
``items``    puts it together, files it, and everything a person can change

Nothing here ever writes to the group.
"""
